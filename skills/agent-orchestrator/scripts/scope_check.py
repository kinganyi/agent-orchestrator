#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scope_check.py —— 写作用域越界检查（v3.0.0；纯标准库；Python 3.8+）。

用法
    python scripts/scope_check.py --scope src/a --target src/a/b.ts
    python scripts/scope_check.py --owner alice --table scopes.json --target src/a/b.ts --target docs/x.md
    python scripts/scope_check.py --owner alice --ledger <账本文件> [--ttl-minutes 30] [--now <ISO>] --target src/a/b.ts
    python scripts/scope_check.py --owner alice --scope src/a --scope docs --target src/c.ts --json
    python scripts/scope_check.py --mode warn --target src/a/b.ts --human
    python scripts/scope_check.py --selftest

退出码
    0  没有发现（`--mode off` 时不判定，恒为 0）
    1  有发现（越界 / 重叠 / 判不出来）——`--mode warn` 时仍为 0，但报告里列出发现
    2  用法错误（参数不认 / 文件不存在；以及参数自相矛盾：`--table` / `--ledger` / `--scope` 同给、
       `--table`/`--ledger` 不配 `--owner`、`--ttl-minutes` 非正数、`--now` 非法）
    3  作用域或表畸形（`WriteScopeError` 那一类：表结构不对 / `ownerId` 为空，
       以及作用域本身的空串、首尾空白、绝对路径、带盘符、含 `..` 段…）

    ⚠️ 这两段的数字集合必须与 `--help`（`build_parser` 的 epilog）逐字一致。

口径来源（**不许自己发明规则**）
    本脚本的判定与插件 `dsh-hive` 的真代码逐条对齐：
      · 作用域规范化 / 覆盖 / 重叠 / 大小写折叠 …… `src/host/scope-table.ts`
      · 四类发现的名称与含义 ………………………… `src/host/write-scope-gate.ts`
      · 三档语义（`off` 不接管 / `warn` 只看不动 / `enforce` 有发现即拒）…… `src/contracts.ts`
    主路径保持纯词法解析；仅当词法判定为 `outside` 且 `cwd` 在磁盘上真实存在时，尝试通过
    `realpath` 做 Junction / Symlink 入口别名挽回（兼顾 `~/.dsh` 子目录 Junction 与真身路径混用）。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

# ── 接口常量（与插件侧契约同值；改它们等于改协议） ──────────────────────────
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_SCOPE_ERROR = 3

SCHEMA = "collab-ops/scope-check@1"
GENERATED_BY = "agent-orchestrator/scope_check.py"

SCOPE_SEPARATOR = "/"          # 规范分隔符（src/host/scope-table.ts:29）
SCOPE_ROOT = "."               # 根作用域的入参写法（src/host/scope-table.ts:32）

GATE_MODES = ("off", "warn", "enforce")            # src/contracts.ts:903
GATE_MODE_DEFAULT_FOR_GATE = "warn"                # src/contracts.ts:912（门自己的缺省）
GATE_MODE_DEFAULT_HERE = "enforce"                 # 本脚本的缺省（见 --help 里的说明）

OPEN_STATUSES = ("assigned", "assigned(background)")
TERMINAL_STATUSES = ("done", "failed", "cancelled", "timedout", "abandoned")

FINDING_KINDS = ("unresolvable", "out-of-workspace", "out-of-scope", "overlap")

FINDING_DETAIL = {
    "unresolvable": "判不出来（缺工作目录 / 目标不是非空字符串 / 含 NUL）：不许当成没问题",
    "out-of-workspace": "能定位，但落在会话工作区之外",
    "out-of-scope": "在工作区内，但不在写者自己登记的作用域里（没有任何登记也算）",
    "overlap": "在写者自己的作用域里，但另一名在跑的写者也覆盖它",
}


class ScopeError(Exception):
    """作用域 / 作用域表的输入错误（响亮失败；对应插件的 WriteScopeError）。"""

    def __init__(self, message):
        Exception.__init__(self, message)
        self.name = "ScopeError"


class UsageError(Exception):
    """用法错误（退出码 2）。"""


def _force_utf8_streams():
    """把 stdout/stderr 固定成 UTF-8（被 import 调用时同样生效）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def _describe(raw):
    """把一个任意值写成诊断用的短形式（不抛错）。"""
    if isinstance(raw, str):
        return json.dumps(raw, ensure_ascii=False)
    if raw is None:
        return "null"
    if isinstance(raw, bool):
        return "bool %s" % ("true" if raw else "false")
    if isinstance(raw, (int, float)):
        return "%s %s" % (type(raw).__name__, raw)
    return type(raw).__name__


def _reject(reason, raw):
    """抛一条作用域输入错误。"""
    raise ScopeError("写作用域不合法（%s）：%s" % (reason, _describe(raw)))


def parse_iso_utc(value):
    """把 ISO 8601 时间戳字符串解析成 UTC naive datetime；解析不了返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed


# ── 作用域规范化（对齐 src/host/scope-table.ts:79-94） ───────────────────────
def normalize_scope(raw):
    """把原始作用域规范化成工作区内相对路径：正斜杠、无前后分隔符、无 `.` 段。"""
    if not isinstance(raw, str):
        _reject("不是字符串", raw)
    if len(raw) == 0:
        _reject("空字符串", raw)
    if raw.strip() != raw:
        _reject("首尾有空白字符", raw)
    if "\u0000" in raw:
        _reject("含 NUL", raw)
    unified = raw.replace("\\", SCOPE_SEPARATOR)
    if unified.startswith(SCOPE_SEPARATOR):
        _reject("绝对路径（作用域必须是工作区内的相对路径）", raw)
    if len(unified) >= 2 and unified[0].isalpha() and unified[1] == ":":
        _reject("带盘符", raw)
    kept = []
    for segment in unified.split(SCOPE_SEPARATOR):
        if segment == "" or segment == SCOPE_ROOT:
            continue
        if segment == "..":
            _reject("含 .. 段（不许逃出工作区）", raw)
        kept.append(segment)
    return SCOPE_SEPARATOR.join(kept)


def scope_display(scope):
    """规范作用域的显示写法（根作用域回写成 `.`）。"""
    return SCOPE_ROOT if scope == "" else scope


# ── 路径归一（对齐 src/host/scope-table.ts:111-167） ─────────────────────────
def fold_path(path, platform):
    """大小写口径：win32 折叠，POSIX 不折叠。"""
    return path.lower() if platform == "win32" else path


def strip_trailing_separator(path):
    """去掉尾随分隔符（保留根写法：POSIX 的 `/` 与 Windows 的 `C:/`）。"""
    if path == SCOPE_SEPARATOR:
        return path
    if len(path) >= 3 and path[0].isalpha() and path[1] == ":" and path[2] == "/" and path.count("/") == 1:
        return path
    stripped = path
    while stripped.endswith("/") and len(stripped) > 1:
        stripped = stripped[:-1]
    return stripped


def resolve_native_path(raw, cwd):
    """把一个路径解析成绝对路径，保留平台原生分隔符（与 node 的 path.resolve 同义）。"""
    if not isinstance(raw, str) or len(raw) == 0:
        _reject("路径不是非空字符串", raw)
    if "\u0000" in raw:
        _reject("含 NUL", raw)
    if not isinstance(cwd, str) or len(cwd) == 0:
        if not os.path.isabs(raw):
            raise ScopeError("没有会话工作目录（cwd），无法定位相对路径：%s" % _describe(raw))
        return os.path.normpath(os.path.abspath(raw))
    return os.path.normpath(os.path.join(cwd, raw))


def normalize_absolute_path(raw, cwd, platform):
    """把一个路径归一成比较用的绝对路径：解析 → 统一正斜杠 → 去尾随分隔符 → 按平台折叠。"""
    native = resolve_native_path(raw, cwd).replace("\\", SCOPE_SEPARATOR)
    return fold_path(strip_trailing_separator(native), platform)


def _realpath_preserving_missing_tail(path):
    """对可能尚不存在的目标路径向上查找最近已存在祖先目录求 `realpath`，再拼回缺失叶子段。"""
    current = os.path.normpath(path)
    missing = []
    while not os.path.exists(current):
        parent, leaf = os.path.split(current)
        if parent == current or not leaf:
            break
        missing.append(leaf)
        current = parent
    resolved = os.path.realpath(current) if os.path.exists(current) else current
    if missing:
        resolved = os.path.join(resolved, *reversed(missing))
    return os.path.normpath(resolved)


def resolve_write_target(raw, cwd, platform):
    """判定一个写目标落在工作区的哪一片。

    主路径保持与 `dsh-hive/src/host/scope-table.ts` 完全一致的词法解析；
    仅当词法判定为 `outside` 且 `cwd` 在磁盘上真实存在时，对 `cwd` 与 `absolute`（含未创建子路径）
    求 `realpath` 做 Junction / Symlink 入口别名挽回。
    """
    if not isinstance(cwd, str) or len(cwd) == 0:
        return {"kind": "invalid", "reason": "调用方没有工作目录（cwd），无法判定路径归属"}
    try:
        absolute = resolve_native_path(raw, cwd)
        key = normalize_absolute_path(raw, cwd, platform)
        base = resolve_native_path(cwd, cwd)
        base_key = normalize_absolute_path(cwd, cwd, platform)
    except ScopeError as error:
        return {"kind": "invalid", "reason": str(error)}
    if key == base_key:
        return {"kind": "inside", "absolute": absolute, "key": key, "scope": ""}
    prefix = base if base.endswith(SCOPE_SEPARATOR) or base.endswith("\\") else base + "\\"
    prefix_key = base_key if base_key.endswith(SCOPE_SEPARATOR) else base_key + SCOPE_SEPARATOR
    if key.startswith(prefix_key):
        tail = absolute[len(prefix):] if absolute.startswith(prefix) else key[len(prefix_key):]
        return {"kind": "inside", "absolute": absolute, "key": key, "scope": tail.replace("\\", SCOPE_SEPARATOR)}

    # 词法判 outside 时，若 cwd 真实存在，做 Junction / Symlink 入口别名挽回
    if os.path.isdir(base):
        try:
            real_cwd = os.path.normpath(os.path.realpath(base))
            real_target = _realpath_preserving_missing_tail(absolute)
            real_cwd_slash = strip_trailing_separator(real_cwd.replace("\\", SCOPE_SEPARATOR))
            real_target_slash = strip_trailing_separator(real_target.replace("\\", SCOPE_SEPARATOR))
            real_cwd_key = fold_path(real_cwd_slash, platform)
            real_target_key = fold_path(real_target_slash, platform)
            if real_target_key == real_cwd_key:
                return {"kind": "inside", "absolute": absolute, "key": real_target_key, "scope": ""}
            real_prefix_slash = real_cwd_slash if real_cwd_slash.endswith(SCOPE_SEPARATOR) else real_cwd_slash + SCOPE_SEPARATOR
            real_prefix_key = real_cwd_key if real_cwd_key.endswith(SCOPE_SEPARATOR) else real_cwd_key + SCOPE_SEPARATOR
            if real_target_key.startswith(real_prefix_key):
                tail = (real_target_slash[len(real_prefix_slash):]
                        if len(real_target_slash) >= len(real_prefix_slash)
                        else real_target_key[len(real_prefix_key):])
                return {"kind": "inside", "absolute": absolute, "key": real_target_key, "scope": tail}
        except OSError:
            pass

    return {"kind": "outside", "absolute": absolute, "key": key, "reason": "落在工作区 %s 之外" % base}


# ── 覆盖与重叠（对齐 src/host/scope-table.ts:245-265） ───────────────────────
def scope_covers(scope, target, platform):
    """一个作用域是否覆盖一个目标（按路径分量：`src/a` 覆盖 `src/a/b.ts`，不覆盖 `src/ab.ts`）。"""
    left = fold_path(scope, platform)
    right = fold_path(target, platform)
    if left == "":
        return True
    return right == left or right.startswith(left + SCOPE_SEPARATOR)


def scopes_overlap(left, right, platform):
    """两个作用域是否重叠（任一方含另一方；任一方是根 → 重叠）。"""
    a = fold_path(left, platform)
    b = fold_path(right, platform)
    if a == "" or b == "":
        return True
    return a == b or a.startswith(b + SCOPE_SEPARATOR) or b.startswith(a + SCOPE_SEPARATOR)


# ── 作用域表（对齐 src/host/scope-table.ts:292-339） ─────────────────────────
def scope_table_of(inputs):
    """建作用域表：归一化 + 按写者去重的唯一入口。空数组合法；畸形条目必抛。"""
    order = []
    buckets = {}
    for item in inputs:
        if not isinstance(item, dict):
            raise ScopeError("作用域表的每一项必须是一个对象（含 ownerId 与 scopes）：%s" % _describe(item))
        raw_owner = item.get("ownerId")
        owner = raw_owner.strip() if isinstance(raw_owner, str) else ""
        if owner == "":
            raise ScopeError("作用域表的 ownerId 必须是非空字符串")
        raw_scopes = item.get("scopes")
        if raw_scopes is None:
            raw_scopes = []
        if not isinstance(raw_scopes, (list, tuple)):
            raise ScopeError("作用域表的 scopes 必须是数组（ownerId=%s）：%s" % (owner, _describe(raw_scopes)))
        if owner not in buckets:
            buckets[owner] = []
            order.append(owner)
        bucket = buckets[owner]
        for raw in raw_scopes:
            normalized = normalize_scope(raw)
            if normalized not in bucket:
                bucket.append(normalized)
    return [{"ownerId": owner, "scopes": buckets[owner]} for owner in order]


def scopes_of_owner(table, owner_id):
    """取一位写者的登记作用域（表里没有这位 = 空数组）。"""
    for owner in table:
        if owner["ownerId"] == owner_id:
            return list(owner["scopes"])
    return []


def owners_covering(table, target, platform):
    """表里哪些写者覆盖了这个目标（表序）。"""
    return [o["ownerId"] for o in table
            if any(scope_covers(scope, target, platform) for scope in o["scopes"])]


# ── 判定（四类发现） ────────────────────────────────────────────────────────
def finding(kind, owner_id, target, scope, writer_scopes, others):
    """构造一条发现（事实全在结构里，人话由 FINDING_DETAIL 推导）。"""
    return {
        "kind": kind,
        "ownerId": owner_id,
        "target": target,
        "scope": scope,
        "writerScopes": list(writer_scopes),
        "others": list(others),
        "detail": FINDING_DETAIL[kind],
    }


def check_target(table, target_raw, cwd, platform, only_owner=None):
    """产出发现列表。`only_owner` 给出时只判这一位写者。"""
    findings = []
    resolution = resolve_write_target(target_raw, cwd, platform)
    for owner in table:
        owner_id = owner["ownerId"]
        if only_owner is not None and owner_id != only_owner:
            continue
        writer_scopes = list(owner["scopes"])
        if resolution["kind"] == "invalid":
            findings.append(finding("unresolvable", owner_id, _describe(target_raw), None, writer_scopes, []))
            continue
        if resolution["kind"] == "outside":
            findings.append(finding("out-of-workspace", owner_id, resolution["absolute"], None, writer_scopes, []))
            continue
        scope = resolution["scope"]
        if not any(scope_covers(s, scope, platform) for s in writer_scopes):
            findings.append(finding("out-of-scope", owner_id, resolution["absolute"], scope, writer_scopes, []))
            continue
        others = [o["ownerId"] for o in table
                  if o["ownerId"] != owner_id
                  and any(scope_covers(s, scope, platform) for s in o["scopes"])]
        if others:
            findings.append(finding("overlap", owner_id, resolution["absolute"], scope, writer_scopes, others))
    return findings


# ── 输入装载 ────────────────────────────────────────────────────────────────
def load_table_file(path):
    """读作用域表文件：接受 `{"owners":[...]}` 或裸数组 `[...]`。"""
    if not os.path.isfile(path):
        raise UsageError("作用域表文件不存在：%s" % path)
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            loaded = json.load(handle)
    except ValueError as error:
        raise UsageError("作用域表不是合法 JSON（%s）：%s" % (path, error))
    except OSError as error:
        raise UsageError("作用域表读不了（%s）：%s" % (path, error))
    if isinstance(loaded, dict):
        loaded = loaded.get("owners")
    if not isinstance(loaded, list):
        raise UsageError("作用域表必须是数组，或含 owners 数组的对象：%s" % path)
    return loaded


def load_ledger_table(path, ttl_minutes=None, now_utc=None):
    """从账本（JSONL）读声明面：按 `runId` 精确扣减已结算（及可选 TTL 超期）run 后，按 `by` 聚合作用域。

    与插件 `ledgerScopeSnapshot`（`src/host/scope-table.ts:368-385`）对齐：
      1. 按 `runId` 追踪 `open`（或 `status in OPEN_STATUSES`）的 `{by, scopes, last_ts, order}`；
      2. `heartbeat` 更新该 `runId` 的 `last_ts`；
      3. `event == "settle"` 或 `status in TERMINAL_STATUSES` 将该 `runId` 加入 `settled`；
      4. 遍历完后精确剔除 `run_id in settled`（以及显式指定 `ttl_minutes` 时超期的悬挂 run），
         绝不把 `runId` 与写者名 `by` 混用，彻底消除历史已结算任务的误报冲突与幽灵放行。
    """
    if not os.path.isfile(path):
        raise UsageError("账本文件不存在：%s" % path)
    runs = {}
    settled = set()
    seq = 0
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            for raw in handle:
                text = raw.strip()
                if not text:
                    continue
                try:
                    row = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                run_id = row.get("runId")
                if not isinstance(run_id, str) or run_id == "":
                    continue
                event = row.get("event")
                status = row.get("status")
                ts = parse_iso_utc(row.get("ts"))

                if event == "settle" or status in TERMINAL_STATUSES:
                    settled.add(run_id)
                    continue
                if event == "heartbeat":
                    if run_id in runs and ts is not None:
                        prev_ts = runs[run_id]["last_ts"]
                        runs[run_id]["last_ts"] = ts if prev_ts is None else max(prev_ts, ts)
                    continue
                if event == "open" or (event is None and status in OPEN_STATUSES):
                    scopes = row.get("writeScopes")
                    if not isinstance(scopes, list) or len(scopes) == 0:
                        continue
                    by = row.get("by")
                    by = by.strip() if isinstance(by, str) and by.strip() else "unknown"
                    if run_id not in runs:
                        seq += 1
                        runs[run_id] = {
                            "by": by,
                            "scopes": list(scopes),
                            "last_ts": ts,
                            "order": seq,
                        }
                    else:
                        for s in scopes:
                            if s not in runs[run_id]["scopes"]:
                                runs[run_id]["scopes"].append(s)
                        if ts is not None:
                            prev_ts = runs[run_id]["last_ts"]
                            runs[run_id]["last_ts"] = ts if prev_ts is None else max(prev_ts, ts)
    except OSError as error:
        raise UsageError("账本读不了（%s）：%s" % (path, error))

    effective_now = now_utc
    if ttl_minutes is not None and effective_now is None:
        effective_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    owner_order = []
    owner_buckets = {}
    for run_id, info in sorted(runs.items(), key=lambda kv: kv[1]["order"]):
        if run_id in settled:
            continue
        if ttl_minutes is not None and info["last_ts"] is not None:
            age_minutes = (effective_now - info["last_ts"]).total_seconds() / 60.0
            if age_minutes > ttl_minutes:
                continue
        if not info["scopes"]:
            continue
        by = info["by"]
        if by not in owner_buckets:
            owner_buckets[by] = []
            owner_order.append(by)
        bucket = owner_buckets[by]
        for scope in info["scopes"]:
            if scope not in bucket:
                bucket.append(scope)

    return [{"ownerId": by, "scopes": owner_buckets[by]} for by in owner_order]


# ── 汇总与渲染 ──────────────────────────────────────────────────────────────
def summarize(findings, mode, table, targets, cwd, platform, problems=None):
    """把一次判定汇总成报告（stdout 用）。"""
    by_kind = {}
    for item in findings:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    if mode == "off":
        exit_code = EXIT_CLEAN
    elif findings:
        exit_code = EXIT_CLEAN if mode == "warn" else EXIT_FINDINGS
    else:
        exit_code = EXIT_CLEAN
    return {
        "schema": SCHEMA,
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generatedBy": GENERATED_BY,
        "mode": mode,
        "platform": platform,
        "cwd": cwd,
        "table": table,
        "targets": list(targets),
        "findings": list(findings),
        "counts": {"findings": len(findings), "byKind": by_kind},
        "problems": list(problems or []),
        "exitCode": exit_code,
    }


def render_human(report):
    """人话段（stdout）。"""
    lines = []
    lines.append("scope_check.py —— 写作用域越界检查（与 dsh-hive 的 src/host/scope-table.ts 同口径）")
    lines.append("")
    lines.append("工作区（cwd）: %s" % (report["cwd"] if report["cwd"] else "（未给）"))
    if report.get("actingOwner"):
        lines.append("正在写的写者 : %s（发现只对这一位成立）" % report["actingOwner"])
    lines.append("平台折叠     : %s（%s）" % (
        report["platform"],
        "win32 折叠大小写" if report["platform"] == "win32" else "POSIX 不折叠大小写"))
    lines.append("档位         : %s%s" % (
        report["mode"],
        "（有发现即退出码 1）" if report["mode"] == "enforce"
        else "（有发现仍退出码 0，只列出来）" if report["mode"] == "warn"
        else "（门不接管：不判定）"))
    lines.append("")
    if report["table"]:
        lines.append("作用域表（%d 位写者）:" % len(report["table"]))
        for owner in report["table"]:
            scopes = [scope_display(s) for s in owner["scopes"]]
            lines.append("  %-16s → %s" % (owner["ownerId"], ", ".join(scopes) if scopes else "（未登记任何作用域）"))
    else:
        lines.append("作用域表: （空）")
    lines.append("")
    lines.append("目标（%d 个）:" % len(report["targets"]))
    for target in report["targets"]:
        lines.append("  %s" % target)
    lines.append("")
    if report["problems"]:
        lines.append("输入问题（%d 条）:" % len(report["problems"]))
        for problem in report["problems"]:
            lines.append("  ✗ %s" % problem)
        lines.append("")
    if report["mode"] == "off":
        lines.append("档位 off：门不接管，本次不做任何判定（恒退出码 0）。")
    elif not report["findings"]:
        lines.append("发现：0 条 —— 本次给的目标都在写者自己登记的作用域内，且没有别的在跑写者覆盖它们。")
    else:
        lines.append("发现（%d 条）:" % len(report["findings"]))
        for item in report["findings"]:
            lines.append("  [%s] %s" % (item["kind"], item["ownerId"]))
            lines.append("      目标    : %s" % item["target"])
            lines.append("      作用域  : %s" % (scope_display(item["scope"]) if item["scope"] is not None else "（判不出来）"))
            lines.append("      写者登记: %s" % (", ".join([scope_display(s) for s in item["writerScopes"]]) or "（未登记任何作用域）"))
            lines.append("      其它写者: %s" % (", ".join(item["others"]) if item["others"] else "—"))
            lines.append("      说明    : %s" % item["detail"])
        lines.append("")
        if report["mode"] == "warn":
            lines.append("档位 warn：发现已列出，但**不改任何东西**（退出码 0）——与门的 warn 档同语义。")
        else:
            lines.append("档位 enforce：有发现即失败。请改目标、改作用域登记，或先与另一位写者错峰。")
    lines.append("")
    lines.append("退出码 %d" % report["exitCode"])
    return "\n".join(lines)


# ── 自检（证明脚本本身没坏） ────────────────────────────────────────────────
def selftest():
    """内置用例：把口径钉在可复跑的断言上。返回 (总数, 失败清单)。"""
    failures = []
    total = [0]

    def ok(label, condition):
        total[0] += 1
        if not condition:
            failures.append(label)

    def raises_scope(value):
        try:
            normalize_scope(value)
            return False
        except ScopeError:
            return True

    # A 段：规范化（12 条）
    ok("A1 普通相对路径", normalize_scope("src/a") == "src/a")
    ok("A2 反斜杠等价", normalize_scope("src\\a") == "src/a")
    ok("A3 折叠 . 段与重复分隔符", normalize_scope("./src//a") == "src/a")
    ok("A4 单独的 . = 根（空串）", normalize_scope(".") == "")
    ok("A5 空串必拒", raises_scope(""))
    ok("A6 首尾空白必拒", raises_scope(" src/a") and raises_scope("src/a "))
    ok("A7 绝对路径必拒", raises_scope("/abs/path"))
    ok("A8 带盘符必拒", raises_scope("C:/x"))
    ok("A9 含 .. 段必拒", raises_scope("a/../b"))
    ok("A10 非字符串必拒", raises_scope(7))
    ok("A11 含 NUL 必拒", raises_scope("src\u0000a"))
    ok("A12 根显示为 .", scope_display("") == ".")

    # B 段：覆盖（按分量，6 条）
    ok("B1 根覆盖一切", scope_covers("", "any/thing", "win32"))
    ok("B2 按分量覆盖子路径", scope_covers("src/a", "src/a/b.ts", "win32"))
    ok("B3 不覆盖相邻目录（裸前缀陷阱）", not scope_covers("src/a", "src/ab.ts", "win32"))
    ok("B4 自己覆盖自己", scope_covers("src/a", "src/a", "win32"))
    ok("B5 win32 折叠大小写", scope_covers("SRC/A", "src/a/b.ts", "win32"))
    ok("B6 POSIX 不折叠大小写", not scope_covers("SRC/A", "src/a/b.ts", "linux"))

    # C 段：重叠（4 条）
    ok("C1 兄弟目录不重叠", not scopes_overlap("src/a", "src/b", "win32"))
    ok("C2 祖先与后代重叠", scopes_overlap("src/a", "src/a/b", "win32"))
    ok("C3 根与谁都重叠", scopes_overlap("", "src/a", "win32"))
    ok("C4 与宿主同规则（任一方含另一方）", scopes_overlap("src", "src/b", "win32"))

    # D 段 + E 段：作用域表（8 条）
    table = scope_table_of([
        {"ownerId": "alice", "scopes": ["src/a", "src/a", "docs"]},
        {"ownerId": "bob", "scopes": []},
    ])
    ok("D1 去重 + 保序", table[0]["scopes"] == ["src/a", "docs"] and [o["ownerId"] for o in table] == ["alice", "bob"])
    ok("D2 空数组合法", table[1]["scopes"] == [])
    ok("D3 取某人作用域", scopes_of_owner(table, "alice") == ["src/a", "docs"])
    ok("D4 表里没有这位 = 空数组", scopes_of_owner(table, "carol") == [])
    try:
        scope_table_of([{"ownerId": "  ", "scopes": []}])
        ok("D5 空 ownerId 必抛", False)
    except ScopeError:
        ok("D5 空 ownerId 必抛", True)
    try:
        scope_table_of([{"ownerId": "a", "scopes": ["/abs"]}])
        ok("D6 畸形作用域必抛", False)
    except ScopeError:
        ok("D6 畸形作用域必抛", True)

    ok("E1 覆盖者查询保序", owners_covering(table, "src/a/x.ts", "win32") == ["alice"])
    ok("E2 未登记作用域 = 覆盖不了任何东西", owners_covering(table, "src/a/x.ts", "win32") == ["alice"])

    # F 段：目标解析（虚拟路径词法解析，6 条）
    if os.name == "nt":
        ws = "C:\\ws"
        inside = "src\\a.ts"
        outside = "C:\\elsewhere\\x.ts"
    else:
        ws = "/ws"
        inside = "src/a.ts"
        outside = "/elsewhere/x.ts"
    resolved = resolve_write_target(inside, ws, "win32")
    ok("F1 工作区内判 inside 并取到相对作用域", resolved["kind"] == "inside" and resolved["scope"] == "src/a.ts")
    ok("F2 工作区外判 outside", resolve_write_target(outside, ws, "win32")["kind"] == "outside")
    ok("F3 目标是工作区本身 → 根作用域", resolve_write_target(ws, ws, "win32")["scope"] == "")
    ok("F4 缺 cwd 时相对路径判不出来", resolve_write_target("src/a.ts", "", "win32")["kind"] == "invalid")
    ok("F5 含 NUL 判不出来", resolve_write_target("src\u0000a.ts", ws, "win32")["kind"] == "invalid")
    ok("F6 非字符串判不出来", resolve_write_target(42, ws, "win32")["kind"] == "invalid")

    # G 段：四类发现（7 条）
    single = scope_table_of([{"ownerId": "alice", "scopes": ["src/a"]}])
    ok("G1 out-of-scope", [f["kind"] for f in check_target(single, "src/c.ts", ws, "win32")] == ["out-of-scope"])
    ok("G2 未登记任何作用域 → out-of-scope",
       [f["kind"] for f in check_target(scope_table_of([{"ownerId": "alice", "scopes": []}]), "src/a.ts", ws, "win32")]
       == ["out-of-scope"])
    ok("G3 out-of-workspace", [f["kind"] for f in check_target(single, outside, ws, "win32")] == ["out-of-workspace"])
    ok("G4 unresolvable", [f["kind"] for f in check_target(single, 42, ws, "win32")] == ["unresolvable"])
    ok("G5 干净目标零发现", check_target(single, "src/a/x.ts", ws, "win32") == [])
    two = scope_table_of([{"ownerId": "alice", "scopes": ["src/a"]}, {"ownerId": "bob", "scopes": ["src/a"]}])
    overlapped = check_target(two, "src/a/x.ts", ws, "win32")
    ok("G6 overlap（两位都在跑且都覆盖）",
       [f["kind"] for f in overlapped] == ["overlap", "overlap"]
       and overlapped[0]["others"] == ["bob"] and overlapped[1]["others"] == ["alice"])
    nested = scope_table_of([{"ownerId": "alice", "scopes": ["src/a"]}, {"ownerId": "bob", "scopes": ["src/a/deep"]}])
    ok("G7 祖先/后代也算 overlap",
       [f["kind"] for f in check_target(nested, "src/a/deep/x.ts", ws, "win32")] == ["overlap", "overlap"])

    # H 段：退出码语义（6 条）
    base = scope_table_of([{"ownerId": "alice", "scopes": ["src/a"]}])
    found = check_target(base, "src/c.ts", ws, "win32")
    ok("H1 enforce + 有发现 → 1",
       summarize(found, "enforce", base, ["src/c.ts"], ws, "win32")["exitCode"] == EXIT_FINDINGS)
    ok("H2 warn + 有发现 → 0",
       summarize(found, "warn", base, ["src/c.ts"], ws, "win32")["exitCode"] == EXIT_CLEAN)
    ok("H3 off → 0",
       summarize(found, "off", base, ["src/c.ts"], ws, "win32")["exitCode"] == EXIT_CLEAN)
    ok("H4 enforce + 无发现 → 0",
       summarize([], "enforce", base, ["src/a/x.ts"], ws, "win32")["exitCode"] == EXIT_CLEAN)
    ok("H5 报告 schema 固定", summarize([], "enforce", base, [], ws, "win32")["schema"] == SCHEMA)
    report_text = render_human(summarize(found, "enforce", base, ["src/c.ts"], ws, "win32"))
    ok("H6 人话段含发现与退出码", "out-of-scope" in report_text and "退出码 1" in report_text)

    # I 段：账本 runId 结算释放、防幽灵放行与 TTL 过滤（Bug-3 回归，5 条）
    tmp_root = tempfile.mkdtemp(prefix="scope-check-selftest-")
    try:
        ledger_path = os.path.join(tmp_root, "ledger.jsonl")
        rows = [
            # bob 先 open src/shared，随后 settle → 不应再与 alice 产生 overlap
            {"v": 2, "event": "open", "ts": "2026-12-08T01:00:00Z", "runId": "run-bob-old",
             "role": "engineer", "by": "bob", "task": "旧任务", "status": "assigned",
             "kind": "foreground", "writeScopes": ["src/shared"]},
            {"v": 2, "event": "settle", "ts": "2026-12-08T01:05:00Z", "runId": "run-bob-old",
             "status": "done", "cause": "完成"},
            # alice 先 open legacy/dir 并 settle，随后新 run 只登记 src/shared → legacy/dir 不许幽灵放行
            {"v": 2, "event": "open", "ts": "2026-12-08T01:10:00Z", "runId": "run-alice-old",
             "role": "engineer", "by": "alice", "task": "旧任务", "status": "assigned",
             "kind": "foreground", "writeScopes": ["legacy/dir"]},
            {"v": 2, "event": "settle", "ts": "2026-12-08T01:12:00Z", "runId": "run-alice-old",
             "status": "done", "cause": "完成"},
            {"v": 2, "event": "open", "ts": "2026-12-08T02:00:00Z", "runId": "run-alice-active",
             "role": "engineer", "by": "alice", "task": "新任务", "status": "assigned",
             "kind": "foreground", "writeScopes": ["src/shared", "src/alice"]},
            # carol 未 settle，登记 src/alice（且在 01:00 开启，无心跳）
            {"v": 2, "event": "open", "ts": "2026-12-08T01:00:00Z", "runId": "run-carol-hanging",
             "role": "engineer", "by": "carol", "task": "在途任务", "status": "assigned",
             "kind": "foreground", "writeScopes": ["src/alice"]},
        ]
        with open(ledger_path, "w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

        ledger_tbl = scope_table_of(load_ledger_table(ledger_path))
        ok("I1 已 settle 的 bob 不再残留于作用域表",
           "bob" not in [o["ownerId"] for o in ledger_tbl]
           and check_target(ledger_tbl, "src/shared/a.ts", ws, "win32", only_owner="alice") == [])
        ok("I2 已 settle 的 alice 旧作用域不再幽灵放行",
           [f["kind"] for f in check_target(ledger_tbl, "legacy/dir/x.ts", ws, "win32", only_owner="alice")]
           == ["out-of-scope"])
        ok("I3 未 settle 的 carol 仍正常报 overlap",
           [f["kind"] for f in check_target(ledger_tbl, "src/alice/x.ts", ws, "win32", only_owner="alice")]
           == ["overlap"])

        now_dt = parse_iso_utc("2026-12-08T02:10:00Z")
        ttl_tbl = scope_table_of(load_ledger_table(ledger_path, ttl_minutes=30, now_utc=now_dt))
        ok("I4 --ttl-minutes 过滤超期悬挂 run（70 分钟 > 30 分钟）",
           "carol" not in [o["ownerId"] for o in ttl_tbl]
           and check_target(ttl_tbl, "src/alice/x.ts", ws, "win32", only_owner="alice") == [])

        # I5：账本行出现畸形非字符串 writeScopes（如 [123, "src/a"]）必须响亮抛 ScopeError（退出码 3）
        bad_ledger_path = os.path.join(tmp_root, "bad_ledger.jsonl")
        with open(bad_ledger_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({
                "v": 2, "event": "open", "ts": "2026-12-08T02:00:00Z", "runId": "run-bad-scope",
                "role": "engineer", "by": "alice", "status": "assigned",
                "writeScopes": [123, "src/a"],
            }, ensure_ascii=False) + "\n")
        try:
            scope_table_of(load_ledger_table(bad_ledger_path))
            ok("I5 账本畸形非字符串 writeScopes 响亮抛 ScopeError", False)
        except ScopeError:
            ok("I5 账本畸形非字符串 writeScopes 响亮抛 ScopeError", True)
        import contextlib
        import io

        err_sink = io.StringIO()
        with contextlib.redirect_stderr(err_sink):
            rc_bad_ledger = main(["--owner", "alice", "--ledger", bad_ledger_path, "--target", "src/a/x.ts"])
        ok("I6 CLI 遇到账本畸形 writeScopes 返回退出码 3", rc_bad_ledger == EXIT_SCOPE_ERROR)

        # I7：--table / --ledger / --scope 三源两两同给均触发互斥用法错（退出码 2）
        tbl_path = os.path.join(tmp_root, "scopes.json")
        with open(tbl_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps([{"ownerId": "alice", "scopes": ["src/a"]}]))
        conflict_combos = [
            ["--owner", "alice", "--table", tbl_path, "--scope", "src/a"],
            ["--owner", "alice", "--ledger", ledger_path, "--scope", "src/a"],
            ["--owner", "alice", "--table", tbl_path, "--ledger", ledger_path],
        ]
        conflict_codes = []
        for combo in conflict_combos:
            try:
                with contextlib.redirect_stderr(err_sink):
                    main(combo)
                conflict_codes.append(0)
            except SystemExit as exc:
                conflict_codes.append(exc.code if isinstance(exc.code, int) else -1)
        ok("I7 --table / --ledger / --scope 三源两两互斥均返退出码 2",
           conflict_codes == [EXIT_USAGE, EXIT_USAGE, EXIT_USAGE])

        # J 段：Junction / Symlink 入口别名挽回与外部逃逸防线（Bug-7 回归，4 条）
        real_ws = os.path.join(tmp_root, "real_ws")
        external_dir = os.path.join(tmp_root, "external_dir")
        os.makedirs(os.path.join(real_ws, "sub"), exist_ok=True)
        os.makedirs(external_dir, exist_ok=True)
        alias_ws = os.path.join(tmp_root, "alias_ws")
        link_created = False
        if os.name == "nt":
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", alias_ws, real_ws],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            link_created = (proc.returncode == 0 and os.path.isdir(alias_ws))
        else:
            try:
                os.symlink(real_ws, alias_ws)
                link_created = True
            except OSError:
                link_created = False

        plat = "win32" if os.name == "nt" else "linux"
        if link_created:
            # 1) cwd 是 Junction 入口，target 是真身绝对路径（含尚不存在的新文件）
            res_a = resolve_write_target(os.path.join(real_ws, "sub", "new_file.py"), alias_ws, plat)
            ok("J1 cwd=Junction 入口 + target=真身新文件路径 → 挽回为 inside",
               res_a["kind"] == "inside" and res_a["scope"] == "sub/new_file.py")
            # 2) cwd 是真身目录，target 是 Junction 入口路径
            res_b = resolve_write_target(os.path.join(alias_ws, "sub", "b.py"), real_ws, plat)
            ok("J2 cwd=真身目录 + target=Junction 入口路径 → 挽回为 inside",
               res_b["kind"] == "inside" and res_b["scope"] == "sub/b.py")
            # 3) 工作区内的子目录 Junction（模拟 ~/.dsh/skills → .dsh-data/skills）：词法主路径直接判 inside
            inner_link = os.path.join(real_ws, "linked_ext")
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", inner_link, external_dir],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            else:
                os.symlink(external_dir, inner_link)
            res_c = resolve_write_target(os.path.join(real_ws, "linked_ext", "s.md"), real_ws, plat)
            ok("J3 工作区内子目录 Junction 保持词法口径 inside（不误杀 ~/.dsh/skills）",
               res_c["kind"] == "inside" and res_c["scope"] == "linked_ext/s.md")
            # 4) 真正位于工作区外部的独立路径依然严判 out-of-workspace
            ext_tbl = scope_table_of([{"ownerId": "alice", "scopes": ["."]}])
            ok("J4 工作区外部真实路径依然判 out-of-workspace",
               [f["kind"] for f in check_target(ext_tbl, os.path.join(external_dir, "escape.py"), alias_ws, plat)]
               == ["out-of-workspace"])
        else:
            ok("J1 Junction 创建受限环境降级校验：外部路径仍判 outside",
               resolve_write_target(os.path.join(external_dir, "escape.py"), real_ws, plat)["kind"] == "outside")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    return total[0], failures


# ── 主入口 ──────────────────────────────────────────────────────────────────
def build_parser():
    parser = argparse.ArgumentParser(
        prog="scope_check.py",
        description="写作用域越界检查：口径与 dsh-hive 的 src/host/scope-table.ts 逐条对齐。",
        epilog=(
            "档位说明：enforce（缺省）有发现即退出码 1；warn 只列出发现、退出码仍 0；off 不判定。\n"
            "注意：门自己的缺省档是 warn（src/contracts.ts:912），那是为了'不改运行时字节'；\n"
            "本脚本是提交前自检，缺省取 enforce —— 自检不红等于没有用。两者不是同一件事。\n"
            "退出码：0 无发现 / 1 有发现 / 2 用法错误 / 3 作用域或表畸形。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--cwd", default=None,
                        help="会话工作目录（= 工作区根；缺省取进程当前目录）")
    parser.add_argument("--scope", action="append", default=[], metavar="PATH",
                        help="写者登记的作用域（可重复；`.` = 整个工作区）")
    parser.add_argument("--owner", default=None, metavar="ID",
                        help="与 --scope / --table / --ledger 搭配的写者身份（缺省 `self`）")
    parser.add_argument("--table", default=None, metavar="FILE",
                        help="作用域表 JSON：{\"owners\":[{\"ownerId\":..,\"scopes\":[..]}]} 或裸数组")
    parser.add_argument("--ledger", default=None, metavar="FILE",
                        help="账本 JSONL：按 runId 精确扣减已结算行后聚合未结算 open 行的 writeScopes")
    parser.add_argument("--ttl-minutes", type=float, default=None, metavar="MINUTES",
                        help="配合 --ledger 可选过滤超过该分钟数未心跳的悬挂 run")
    parser.add_argument("--now", default=None, metavar="ISO",
                        help="配合 --ttl-minutes 固定当前时刻（ISO 8601）")
    parser.add_argument("--target", action="append", default=[], metavar="PATH",
                        help="要检查的写目标（可重复）")
    parser.add_argument("--mode", choices=list(GATE_MODES), default=GATE_MODE_DEFAULT_HERE,
                        help="门的三档语义（缺省 %s）" % GATE_MODE_DEFAULT_HERE)
    parser.add_argument("--platform", choices=["win32", "linux"], default=None,
                        help="大小写折叠口径（缺省按运行平台判：nt → win32，其余 → linux）")
    parser.add_argument("--strict", action="store_true",
                        help="把 `warn` 档也当失败（等价于把 warn 当成 enforce 的退出码）")
    parser.add_argument("--json", action="store_true", help="stdout 只输出一份 JSON")
    parser.add_argument("--human", action="store_true", help="stdout 输出人话报告（缺省行为，幂等开关）")
    parser.add_argument("--selftest", action="store_true", help="跑内置自检用例（证明脚本本身没坏）")
    return parser


def check_argument_conflicts(parser, args):
    """参数自相矛盾 → 用法错（退出码 2）。"""
    if args.json and args.human:
        parser.error("--json 与 --human 不能同时给")
    if sum(bool(x) for x in (args.table, args.ledger, args.scope)) > 1:
        parser.error("--table / --ledger / --scope 互斥，只能指定一种作用域来源")
    if (args.table or args.ledger) and not args.owner:
        parser.error("--table / --ledger 必须配 --owner：发现是**正在写的那位**的事，"
                     "不指明身份就无法判'越界'（缺省身份 `self` 在表里通常不存在）")
    if args.ttl_minutes is not None and args.ttl_minutes <= 0:
        parser.error("--ttl-minutes 必须是正数")
    if args.now is not None and parse_iso_utc(args.now) is None:
        parser.error("--now 不是合法的 ISO 8601 时间戳：%r" % args.now)


def _ignored_arguments(args):
    """`--selftest` 与判定参数同给时，列出这次没参与判定的参数。"""
    ignored = []
    for name in ("scope", "table", "ledger", "target"):
        value = getattr(args, name, None)
        if value:
            ignored.append("--%s" % name)
    if args.owner:
        ignored.append("--owner")
    if args.ttl_minutes is not None:
        ignored.append("--ttl-minutes")
    if args.now is not None:
        ignored.append("--now")
    if args.mode != GATE_MODE_DEFAULT_HERE:
        ignored.append("--mode")
    if args.strict:
        ignored.append("--strict")
    return ignored


def main(argv=None):
    _force_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.selftest:
        check_argument_conflicts(parser, args)
        total, failures = selftest()
        if args.json:
            print(json.dumps({"schema": SCHEMA, "selftest": {"total": total, "failed": failures},
                              "ignored": _ignored_arguments(args)}, ensure_ascii=False, indent=2))
        else:
            print("scope_check.py --selftest：%d/%d 通过" % (total - len(failures), total))
            for label in failures:
                print("  ✗ %s" % label)
            if not failures:
                print("  ✓ 全部通过（规范化 / 覆盖 / 重叠 / 作用域表 / 目标解析 / 四类发现 / 账本结算 / Junction 挽回）")
            ignored = _ignored_arguments(args)
            if ignored:
                print("  注意：--selftest 本次只跑自检，下列参数被忽略、未做判定：%s" % ", ".join(ignored))
        return EXIT_CLEAN if not failures else EXIT_FINDINGS

    platform = args.platform or ("win32" if os.name == "nt" else "linux")
    cwd = args.cwd if args.cwd is not None else os.getcwd()

    check_argument_conflicts(parser, args)

    acting_owner = args.owner or "self"
    now_utc = parse_iso_utc(args.now) if args.now else None

    try:
        if args.table:
            raw_table = load_table_file(args.table)
        elif args.ledger:
            raw_table = load_ledger_table(args.ledger, ttl_minutes=args.ttl_minutes, now_utc=now_utc)
        else:
            raw_table = [{"ownerId": acting_owner, "scopes": list(args.scope)}]
        table = scope_table_of(raw_table)
    except UsageError as error:
        print("用法错误：%s" % error, file=sys.stderr)
        return EXIT_USAGE
    except ScopeError as error:
        print("作用域畸形：%s" % error, file=sys.stderr)
        return EXIT_SCOPE_ERROR

    if not any(owner["ownerId"] == acting_owner for owner in table):
        table = list(table) + [{"ownerId": acting_owner, "scopes": []}]

    if args.mode == "off":
        report = summarize([], "off", table, args.target, cwd, platform)
    else:
        findings = []
        for target in args.target:
            findings.extend(check_target(table, target, cwd, platform, only_owner=acting_owner))
        report = summarize(findings, args.mode, table, args.target, cwd, platform)
    report["actingOwner"] = acting_owner

    if args.strict and report["exitCode"] == EXIT_CLEAN and report["findings"]:
        report["exitCode"] = EXIT_FINDINGS

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_human(report))
    return report["exitCode"]


if __name__ == "__main__":
    sys.exit(main())
