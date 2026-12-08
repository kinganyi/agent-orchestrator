#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger_check.py —— 协作账本体检（v3.0.0；纯标准库；Python 3.8+）。

用法
    python scripts/ledger_check.py                       # 默认账本：v2 优先，其次 v1
    python scripts/ledger_check.py --ledger <path>       # 指定账本文件
    python scripts/ledger_check.py --home <dir>          # 指定家目录（默认 $DSH_HOME 或 ~/.dsh）
    python scripts/ledger_check.py --ttl-minutes 30      # 未结算视为超期的阈值
    python scripts/ledger_check.py --now 2026-01-01T00:00:00Z   # 固定"现在"（可复现的判定）
    python scripts/ledger_check.py --json                # stdout 只输出一份 JSON
    python scripts/ledger_check.py --human               # stdout 输出人话摘要（缺省行为，幂等开关）
    python scripts/ledger_check.py --strict              # 把 warn 也算失败（退出码 1）
    python scripts/ledger_check.py --selftest            # 运行内置自检用例

退出码
    0  没有硬违规（error 计数为 0；warn / legacy 可能非零，需要人看一眼）；
       **没有账本 / 空账本也走 0**——但人话段与 `--json` 都明写"本次没有做任何检查"
    1  发现硬违规（未配对 assigned、超期未结算、非法状态、时间倒序、重复/孤儿终态…）
    2  用法错误（参数不认 / 指定的账本文件不存在）
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import json
import os
import shutil
import sys
import tempfile

# ── 接口常量（本脚本自定；改它们等于改协议） ──────────────────────────────────
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

LEDGER_V2_RELATIVE = os.path.join("logs", "collab-ops", "ledger.jsonl")
LEDGER_V1_RELATIVE = os.path.join("logs", "software-team.jsonl")

V1_STATUSES = ("assigned", "assigned(background)", "done", "failed")
TERMINALS = ("done", "failed", "cancelled", "timedout", "abandoned")
OPEN_STATUSES = ("assigned", "assigned(background)")

TASK_MAX_CHARS = 120          # 老写入端的截断长度（role-subagent.js:57）
TTL_MINUTES_DEFAULT = 30      # 经验值：一次委派通常在这个量级内结束；长任务请调大或写心跳
MANUAL_CAUSE = "manual-settlement"
MANUAL_TASK_PREFIXES = ("结算：", "结算:")

ALTERNATE_NO_LEDGER = "没有账本可查"
ALTERNATE_EMPTY_LEDGER = "账本文件为空（0 行；空账本 ≠ 健康）"


def _force_utf8_streams():
    """把 stdout/stderr 固定成 UTF-8（在 main 入口调用，import 调用同样生效）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def parse_ts(value):
    """把时间戳字符串解析成 UTC 的 naive datetime；解析不了返回 None。"""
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


def is_manual_row(entry):
    """人工补写的结算行：任务摘要以「结算：」开头，或 cause 就是那个禁止值。"""
    task = entry.get("task")
    if isinstance(task, str) and task.startswith(MANUAL_TASK_PREFIXES):
        return True
    return entry.get("cause") == MANUAL_CAUSE


class Finding(object):
    """一条发现。`level` ∈ error（硬违规）/ warn（需要人看）/ legacy（历史遗留，只计不改）。"""

    __slots__ = ("level", "check", "line", "message")

    def __init__(self, level, check, line, message):
        self.level = level
        self.check = check
        self.line = line
        self.message = message

    def as_dict(self):
        return {"level": self.level, "check": self.check, "line": self.line, "message": self.message}


def read_entries(path):
    """读账本：返回 (entries, failures)。entries 是 [{line, data}]，failures 是解析失败的行。"""
    entries = []
    failures = []
    with open(path, "r", encoding="utf-8-sig") as handle:
        for number, raw in enumerate(handle, start=1):
            text = raw.strip()
            if not text:
                continue
            try:
                data = json.loads(text)
            except ValueError as error:
                failures.append(Finding("error", "unparsable-line", number, "不是合法 JSON：%s" % error))
                continue
            if not isinstance(data, dict):
                failures.append(Finding("error", "not-an-object", number, "这一行不是 JSON 对象"))
                continue
            entries.append({"line": number, "data": data})
    return entries, failures


def detect_format(entries):
    """判定账本格式：'v2' / 'v1' / 'mixed'。判据 = 行里有没有 `v:2` 或 `runId`。"""
    v2 = sum(1 for item in entries if item["data"].get("v") == 2 or "runId" in item["data"])
    v1 = len(entries) - v2
    if v2 and v1:
        return "mixed"
    return "v2" if v2 else "v1"


def check_common(entries, findings, counts):
    """两种格式共用的检查：必填字段、状态枚举、时间倒序、任务摘要长度。"""
    previous_ts = None
    previous_line = None
    for item in entries:
        number = item["line"]
        data = item["data"]
        ts = parse_ts(data.get("ts"))
        if ts is None:
            findings.append(Finding("error", "bad-ts", number, "ts 缺失或不是 ISO 8601 时间戳：%r" % (data.get("ts"),)))
        elif previous_ts is not None and ts < previous_ts:
            findings.append(Finding(
                "error", "time-order", number,
                "时间倒序：本行 %s 早于第 %s 行的 %s" % (
                    data.get("ts"), previous_line, previous_ts.isoformat() + "Z"),
            ))
        if ts is not None:
            previous_ts = ts
            previous_line = number

        task = data.get("task")
        if isinstance(task, str) and len(task) > TASK_MAX_CHARS:
            findings.append(Finding(
                "warn", "task-too-long", number,
                "任务摘要 %d 字符，超过 %d（写入端会截断；这行像是手写的）" % (len(task), TASK_MAX_CHARS),
            ))
        counts["lines"] += 1


def check_v1(entries, findings, counts, ttl, now):
    """v1（历史格式，只读）检查：按角色最后一条状态的旧语义判未结算。"""
    last_status = {}
    last_line = {}
    last_ts = {}
    open_count = {}
    terminal_count = {}
    for item in entries:
        number = item["line"]
        data = item["data"]
        role = data.get("role")
        status = data.get("status")
        if not isinstance(role, str) or not role:
            findings.append(Finding("error", "missing-role", number, "缺 role 字段"))
            continue
        if not isinstance(status, str) or not status:
            findings.append(Finding("error", "missing-status", number, "缺 status 字段"))
            continue
        if status not in V1_STATUSES + TERMINALS:
            findings.append(Finding("error", "illegal-status", number, "非法状态 %r（允许：%s）" % (status, " / ".join(V1_STATUSES + TERMINALS))))
            continue
        if status not in V1_STATUSES:
            findings.append(Finding("legacy", "post-v1-status", number, "状态 %r 不属于 v1 的四个写点（历史格式里出现，按 legacy 计）" % status))
        if is_manual_row(data):
            findings.append(Finding(
                "legacy", "manual-settlement", number,
                "人工补写的结算行（不冒充执行结果，只计不改）：role=%s status=%s" % (role, status),
            ))
            counts["legacy_manual"] += 1
        if status in OPEN_STATUSES:
            open_count[role] = open_count.get(role, 0) + 1
        else:
            terminal_count[role] = terminal_count.get(role, 0) + 1
        last_status[role] = status
        last_line[role] = number
        last_ts[role] = parse_ts(data.get("ts"))

    for role in sorted(last_status):
        if last_status[role] not in OPEN_STATUSES:
            continue
        counts["unpaired"] += 1
        stamp = last_ts.get(role)
        age_minutes = None if stamp is None else (now - stamp).total_seconds() / 60.0
        if age_minutes is None:
            findings.append(Finding(
                "error", "unpaired-assigned", last_line[role],
                "未配对 assigned：角色 %s 的最后一条状态是 %s，且这行没有可用时间戳" % (role, last_status[role]),
            ))
        elif age_minutes > ttl:
            findings.append(Finding(
                "error", "unpaired-assigned", last_line[role],
                "未配对 assigned（超期 %.0f 分钟 > 阈值 %.0f 分钟 = 僵尸委派）：角色 %s 的最后一条状态是 %s"
                % (age_minutes, ttl, role, last_status[role]),
            ))
        else:
            findings.append(Finding(
                "warn", "unpaired-assigned", last_line[role],
                "未配对 assigned（在心跳窗口内 %.0f 分钟，可能是正常在途）：角色 %s 的最后一条状态是 %s"
                % (age_minutes, role, last_status[role]),
            ))

    for role in sorted(open_count):
        gap = open_count[role] - terminal_count.get(role, 0)
        if gap > 0:
            findings.append(Finding(
                "warn", "queue-gap", None,
                "角色 %s 的未结算差额 = %d（open %d / 终态 %d）：v1 无 runId，只能按队列口径看，不判错"
                % (role, gap, open_count[role], terminal_count.get(role, 0)),
            ))


def check_v2(entries, findings, counts, ttl, now):
    """v2（现行契约）检查：按 runId 精确配对 + 超期未结算 + 孤儿/重复终态。"""
    opens = {}
    settles = {}
    last_seen = {}
    for item in entries:
        number = item["line"]
        data = item["data"]
        event = data.get("event")
        run_id = data.get("runId")
        status = data.get("status")

        if not isinstance(run_id, str) or not run_id:
            findings.append(Finding("error", "missing-runid", number, "v2 行缺 runId（关联键不可省）"))
            continue
        ts = parse_ts(data.get("ts"))
        if ts is not None:
            last_seen[run_id] = ts if run_id not in last_seen else max(last_seen[run_id], ts)

        if event == "open":
            if run_id in opens:
                findings.append(Finding("error", "duplicate-open", number, "同一 runId 重复 open（第 %s 行已开过）" % opens[run_id]["line"]))
            else:
                opens[run_id] = item
            if status not in OPEN_STATUSES:
                findings.append(Finding("error", "illegal-status", number, "open 行的 status 必须是 %s，收到 %r" % (" / ".join(OPEN_STATUSES), status)))
            if not isinstance(data.get("by"), str) or not data.get("by"):
                findings.append(Finding("error", "missing-by", number, "open 行缺 by（谁派的活要能追溯）"))
            if not isinstance(data.get("task"), str) or not data.get("task"):
                findings.append(Finding("error", "missing-task", number, "open 行缺 task（任务摘要不可省）"))
            if data.get("kind") not in ("foreground", "background"):
                findings.append(Finding("error", "bad-kind", number, "open 行的 kind 必须是 foreground / background，收到 %r" % (data.get("kind"),)))
            scopes = data.get("writeScopes")
            if scopes is not None and not (isinstance(scopes, list) and all(isinstance(one, str) for one in scopes)):
                findings.append(Finding("warn", "bad-scopes", number, "writeScopes 必须是字符串数组（收到 %r）" % (scopes,)))
        elif event == "heartbeat":
            if run_id not in opens:
                findings.append(Finding("error", "orphan-heartbeat", number, "心跳行没有对应的 open 行"))
        elif event == "settle":
            settles.setdefault(run_id, []).append(item)
            if status not in TERMINALS:
                findings.append(Finding("error", "illegal-status", number, "终态必须是 %s，收到 %r" % (" / ".join(TERMINALS), status)))
            cause = data.get("cause")
            if not isinstance(cause, str) or not cause.strip():
                findings.append(Finding("error", "missing-cause", number, "结算行缺 cause（人话原因不可省）"))
            elif cause == MANUAL_CAUSE:
                findings.append(Finding("error", "manual-settlement", number, "cause 是禁止值 %r：终态不许人工补写" % MANUAL_CAUSE))
        else:
            findings.append(Finding("error", "bad-event", number, "event 必须是 open / heartbeat / settle，收到 %r" % (event,)))

    for run_id in sorted(opens):
        rows = settles.get(run_id, [])
        if len(rows) > 1:
            findings.append(Finding(
                "error", "duplicate-settle",
                rows[1]["line"],
                "同一 runId 有 %d 条终态行（终态只写一次）：runId=%s" % (len(rows), run_id),
            ))
        elif not rows:
            last = last_seen.get(run_id)
            age_minutes = None if last is None else (now - last).total_seconds() / 60.0
            if age_minutes is None:
                findings.append(Finding("error", "unpaired-assigned", opens[run_id]["line"], "未配对 assigned：runId=%s 既无有效 ts 也无终态" % run_id))
                counts["unpaired"] += 1
            elif age_minutes > ttl:
                findings.append(Finding(
                    "error", "missing-settlement", opens[run_id]["line"],
                    "结算行缺失（超期未结算 %.0f 分钟 > 阈值 %.0f 分钟）：runId=%s 应被兜底轮询结算为 timedout"
                    % (age_minutes, ttl, run_id),
                ))
                counts["unpaired"] += 1
            else:
                findings.append(Finding(
                    "warn", "unpaired-assigned", opens[run_id]["line"],
                    "未配对 assigned（仍在心跳窗口内 %.0f 分钟，可能是正常在跑）：runId=%s" % (age_minutes, run_id),
                ))
                counts["unpaired"] += 1
        else:
            counts["settled"] += 1

    for run_id in sorted(settles):
        if run_id not in opens:
            findings.append(Finding(
                "error", "orphan-settle", settles[run_id][0]["line"],
                "孤儿结算：runId=%s 有终态但没有 open 行" % run_id,
            ))

    counts["opened"] = len(opens)
    counts["open"] = len([one for one in opens if one not in settles])


def summarise(findings, path, kind, counts, strict):
    errors = sum(1 for one in findings if one.level == "error")
    warns = sum(1 for one in findings if one.level == "warn")
    legacy = sum(1 for one in findings if one.level == "legacy")
    failed = errors > 0 or (strict and warns > 0)
    return {
        "ok": not failed,
        "ledger": path,
        "format": kind,
        "checked": True,
        "counts": counts,
        "summary": {"error": errors, "warn": warns, "legacy": legacy},
        "strict": strict,
        "findings": [one.as_dict() for one in findings],
    }


def render_human(report):
    counts = report["counts"]
    lines = []
    lines.append("===== 协作账本体检 =====")
    lines.append("账本：%s" % report["ledger"])
    lines.append("格式：%s；行数：%d（解析失败计入下方 error）" % (report["format"], counts["lines"]))
    if report["format"] == "v2":
        lines.append("run 统计：open %d 个、已结算 %d 个、进行中 %d 个" % (
            counts["opened"], counts["settled"], counts["open"]))
    lines.append("--- 发现（%d 条）---" % len(report["findings"]))
    if not report["findings"]:
        lines.append("（无）")
    for one in report["findings"]:
        where = "第 %s 行" % one["line"] if one["line"] else "全账本"
        lines.append("%-6s %-10s %-16s %s" % (one["level"].upper(), where, one["check"], one["message"]))
    summary = report["summary"]
    lines.append("--- 汇总 ---")
    lines.append("error=%d  warn=%d  legacy=%d  → %s" % (
        summary["error"], summary["warn"], summary["legacy"],
        "干净（没有硬违规）" if report["ok"] else "发现问题",
    ))
    lines.append("提示：legacy 是历史遗留（只计不改）；warn 需要人看一眼但不阻塞；加 --strict 可让 warn 也失败。")
    return "\n".join(lines)


def _report_skipped(args, problem, reason, ledger=None, empty=False):
    """"没有做任何检查"的诚实出口：没有账本与空账本两路共用。"""
    report = {
        "ok": True, "ledger": ledger, "format": None, "checked": False, "empty": bool(empty),
        "counts": {"lines": 0, "opened": 0, "settled": 0, "open": 0, "unpaired": 0, "legacy_manual": 0},
        "summary": {"error": 0, "warn": 0, "legacy": 0}, "strict": args.strict,
        "findings": [], "skipped": problem,
    }
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n")
    else:
        sys.stdout.write(
            "===== 协作账本体检 =====\n"
            "%s\n"
            "格式：未判定（没有一行可判定的内容）；行数：0（解析失败计入下方 error）\n"
            "--- 发现（0 条）---\n"
            "（无）\n"
            "--- 汇总 ---\n"
            "%s\n"
            "**本次没有做任何检查**（%s；这不等于健康）\n"
            % (problem, reason, reason)
        )
    return EXIT_CLEAN


def resolve_ledger(args):
    """默认账本：v2 优先，其次 v1；都不在则返回 (None, 说明)。"""
    if args.ledger:
        if not os.path.isfile(args.ledger):
            return None, "指定的账本文件不存在：%s" % args.ledger
        return args.ledger, None
    home = args.home or os.environ.get("DSH_HOME") or os.path.join(os.path.expanduser("~"), ".dsh")
    v2 = os.path.join(home, LEDGER_V2_RELATIVE)
    v1 = os.path.join(home, LEDGER_V1_RELATIVE)
    if os.path.isfile(v2):
        return v2, None
    if os.path.isfile(v1):
        return v1, None
    return None, "家目录 %s 下没有账本（试过 %s 与 %s）" % (home, v2, v1)


def selftest(as_json=False):
    """内置轻量变异自检：覆盖空账本零证据、v2 正常配对、超期未结算与禁止人工结算。"""
    tmp = tempfile.mkdtemp(prefix="ledger-check-selftest-")
    failures = []
    total = [0]

    def ok(label, cond):
        total[0] += 1
        if not cond:
            failures.append(label)

    def run_cli(cli_args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(cli_args)
        return rc, buf.getvalue()

    try:
        # 1. 空账本 → checked=False, empty=True, EXIT 0
        empty_f = os.path.join(tmp, "empty.jsonl")
        with open(empty_f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("")
        rc1, out1 = run_cli(["--ledger", empty_f, "--json"])
        rep1 = json.loads(out1)
        ok("S1 空账本诚实报 checked=False 且 EXIT 0", rc1 == 0 and rep1["checked"] is False and rep1["empty"] is True)

        # 2. v2 干净配对 → EXIT 0, error=0, settled=1
        clean_f = os.path.join(tmp, "clean.jsonl")
        with open(clean_f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"v": 2, "event": "open", "ts": "2026-12-08T01:00:00Z", "runId": "run-1",
                                 "role": "engineer", "by": "lead", "task": "做功能", "status": "assigned",
                                 "kind": "foreground"}) + "\n")
            fh.write(json.dumps({"v": 2, "event": "settle", "ts": "2026-12-08T01:05:00Z", "runId": "run-1",
                                 "status": "done", "cause": "通过验收"}) + "\n")
        rc2, out2 = run_cli(["--ledger", clean_f, "--now", "2026-12-08T01:10:00Z", "--json"])
        rep2 = json.loads(out2)
        ok("S2 v2 正常 open+settle → EXIT 0 且 settled=1",
           rc2 == 0 and rep2["ok"] is True and rep2["counts"]["settled"] == 1)

        rc2_h, out2_h = run_cli(["--ledger", clean_f, "--now", "2026-12-08T01:10:00Z", "--human"])
        ok("S3 --human 幂等输出人话汇总", rc2_h == 0 and "干净（没有硬违规）" in out2_h)

        # 3. v2 超期未结算 → EXIT 1, missing-settlement
        stale_f = os.path.join(tmp, "stale.jsonl")
        with open(stale_f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"v": 2, "event": "open", "ts": "2026-12-08T01:00:00Z", "runId": "run-zombie",
                                 "role": "engineer", "by": "lead", "task": "未结算任务", "status": "assigned",
                                 "kind": "background"}) + "\n")
        rc3, out3 = run_cli(["--ledger", stale_f, "--now", "2026-12-08T02:00:00Z", "--ttl-minutes", "30", "--json"])
        rep3 = json.loads(out3)
        ok("S4 v2 超期未结算必红（missing-settlement）",
           rc3 == 1 and any(f["check"] == "missing-settlement" for f in rep3["findings"]))

        # 4. 禁止人工补写结算（manual-settlement）→ EXIT 1
        manual_f = os.path.join(tmp, "manual.jsonl")
        with open(manual_f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"v": 2, "event": "open", "ts": "2026-12-08T01:00:00Z", "runId": "run-m",
                                 "role": "qa", "by": "lead", "task": "测试", "status": "assigned",
                                 "kind": "foreground"}) + "\n")
            fh.write(json.dumps({"v": 2, "event": "settle", "ts": "2026-12-08T01:02:00Z", "runId": "run-m",
                                 "status": "done", "cause": "manual-settlement"}) + "\n")
        rc4, out4 = run_cli(["--ledger", manual_f, "--now", "2026-12-08T01:05:00Z", "--json"])
        rep4 = json.loads(out4)
        ok("S5 人工补写 manual-settlement 必红",
           rc4 == 1 and any(f["check"] == "manual-settlement" for f in rep4["findings"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if as_json:
        sys.stdout.write(json.dumps({"ok": not failures, "total": total[0], "failed": failures},
                                    ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write("ledger_check.py --selftest：%d/%d 通过\n" % (total[0] - len(failures), total[0]))
        for item in failures:
            sys.stdout.write("  ✗ %s\n" % item)
    return EXIT_CLEAN if not failures else EXIT_FINDINGS


def main(argv=None):
    _force_utf8_streams()
    parser = argparse.ArgumentParser(
        prog="ledger_check.py",
        description="协作账本体检：未配对 assigned / 非法状态 / 时间倒序 / legacy 行 / 结算行缺失。",
        epilog="退出码：0 干净 / 1 发现问题 / 2 用法错误。加 --strict 可让 warn 也算失败。",
    )
    parser.add_argument("--ledger", help="账本文件路径（默认按 $DSH_HOME 解析）")
    parser.add_argument("--home", help="家目录（默认取 $DSH_HOME，再默认 ~/.dsh）")
    parser.add_argument("--ttl-minutes", type=float, default=TTL_MINUTES_DEFAULT,
                        help="未结算视为超期的阈值（缺省 %d 分钟；经验值，长任务请调大）" % TTL_MINUTES_DEFAULT)
    parser.add_argument("--now", help="把「现在」固定成这个 ISO 8601 时刻（用于可复现判定）")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--json", action="store_true", help="stdout 只输出一份 JSON")
    mode_group.add_argument("--human", action="store_true", help="stdout 输出人话摘要（缺省行为，幂等开关）")
    parser.add_argument("--strict", action="store_true", help="warn 也算失败（退出码 1）")
    parser.add_argument("--selftest", action="store_true", help="运行内置自检用例")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest(as_json=args.json)

    if args.ttl_minutes <= 0:
        parser.error("--ttl-minutes 必须是正数")
    if args.now:
        now = parse_ts(args.now)
        if now is None:
            parser.error("--now 不是合法的 ISO 8601 时间戳：%r" % args.now)
    else:
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    path, problem = resolve_ledger(args)
    if path is None:
        if args.ledger:
            parser.error(problem)
        return _report_skipped(args, problem, ALTERNATE_NO_LEDGER)

    entries, failures = read_entries(path)
    if not entries and not failures:
        return _report_skipped(
            args, "账本文件存在，但一行内容也没有（空账本）：没查到任何东西 ≠ 健康",
            ALTERNATE_EMPTY_LEDGER, ledger=path, empty=True)

    counts = {"lines": 0, "opened": 0, "settled": 0, "open": 0, "unpaired": 0, "legacy_manual": 0}
    findings = list(failures)
    kind = detect_format(entries)
    if kind == "mixed":
        findings.append(Finding("error", "mixed-format", None, "同一个账本里混着 v1 与 v2 行（分不清语义，按违规处置）"))
    check_common(entries, findings, counts)
    if kind == "v2":
        check_v2(entries, findings, counts, args.ttl_minutes, now)
    else:
        check_v1(entries, findings, counts, args.ttl_minutes, now)

    report = summarise(findings, path, kind, counts, args.strict)
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n")
    else:
        sys.stdout.write(render_human(report) + "\n")
    return EXIT_CLEAN if report["ok"] else EXIT_FINDINGS


if __name__ == "__main__":
    sys.exit(main())
