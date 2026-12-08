#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""session_id_probe — 会话标识探测 +（可选）会话注册表对照（v3.0.0）

定位：多会话共用一套记忆 / 台账时，落款、登记、提交前先核实「本会话是谁」。
      模型侧读不到使用方界面上的会话名，只能读宿主注入的会话标识（若宿主提供）；
      本脚本负责「取标识」，注册表（标识 ↔ 会话名映射）由使用方确认维护。

通道（可用性因宿主而异，勿跨宿主照搬）：
  - CODEBUDDY_SESSION_ID : 已在 WorkBuddy 宿主实测可用；同一会话内稳定可读。
  - DSH_SESSION_ID       : 已在 DSH 宿主实测可用；子进程环境自动注入。
  - CLAUDE_SESSION_ID / TERM_SESSION_ID / XDG_SESSION_ID : 候选通道，未核；
    探测到即打印，探测不到如实标 none——「拿不到 ≠ 没有」，不得据此推断宿主能力。

用法：
  python session_id_probe.py                     # 机器可读输出（KEY=VALUE，向下兼容）
  python session_id_probe.py --human             # 人话输出
  python session_id_probe.py --json              # 结构化 JSON 输出
  python session_id_probe.py --registry <file>   # 读会话注册表（markdown 表格）并对照
  python session_id_probe.py --log <file>        # 追加一行自查留痕（JSONL）
  python session_id_probe.py --selftest          # 自证（不依赖环境变量/外部文件）

退出码：0=至少一个通道有值（给了 --registry 时注册表可读）；
        3=无任何通道有值（处置：按「身份未核」路径）；
        1=--registry 给了但读不出 / 解析为空；或 --log 写出失败；
        2=用法错误。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

SCHEMA = "collab-ops/session-id-probe@1"
GENERATED_BY = "agent-orchestrator/session_id_probe.py"

CHANNELS = [
    ("CODEBUDDY_SESSION_ID", "workbuddy", "已实测(2026-10-11)"),
    ("CLAUDE_SESSION_ID", "claude-code 系", "未核"),
    ("DSH_SESSION_ID", "dsh", "已实测"),
    ("TERM_SESSION_ID", "通用终端", "未核"),
    ("XDG_SESSION_ID", "linux", "未核"),
]


def _force_utf8_streams():
    """把 stdout/stderr 固定成 UTF-8，根治 Windows GBK 管道中文乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def probe(environ=None):
    env = environ if environ is not None else os.environ
    out = []
    for name, host, status in CHANNELS:
        v = (env.get(name) or "").strip()
        out.append({"channel": name, "host": host, "status": status, "value": v or None})
    return out


def norm(s):
    """统一去反引号与空白、转小写，并剥去开头的 `session-` 前缀。"""
    cleaned = re.sub(r"[`\s]", "", s or "").lower()
    if cleaned.startswith("session-"):
        cleaned = cleaned[len("session-"):]
    return cleaned


def load_registry(path):
    """读会话注册表（markdown 表格）：返回 `[(raw_code, name), ...]`；读不出返回 None，空表返回 []。"""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
    except OSError:
        return None
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        raw_cell = re.sub(r"[`\s]", "", cells[0]).lower()
        code = norm(cells[0])
        if not code or set(raw_cell) <= set("-: "):
            continue
        if re.fullmatch(r"[0-9a-zA-Z\-]{8,}", code) and cells[1]:
            rows.append((code, cells[1].strip("* ")))
    return rows


def _dedupe_matches(matches):
    """对命中的 `(code, name)` 按 `(code, name)` 去重保序。"""
    seen = set()
    unique = []
    for code, name in matches:
        key = (code, name)
        if key not in seen:
            seen.add(key)
            unique.append({"code": code, "name": name})
    return unique


def decide(env=None, registry=None):
    """执行通道探测与（可选）注册表严格匹配。

    匹配安全纪律（根治短码双向子串劫持）：
      1. 双侧经 `norm()` 统一转小写并剥去开头的 `session-` 前缀；
      2. 优先检查精确全等（`reg_norm == sid_norm`）：若所有命中行的会话名 `name` 唯一则收敛采信，
         命中 ≥2 个不同 `name` 则报歧义；
      3. 无精确全等时，仅允许 `len(reg_norm) >= 8 and len(sid_norm) >= 8 and
         (sid_norm.startswith(reg_norm) or reg_norm.startswith(sid_norm))` 的**严格开头前缀匹配**
         （严禁任意中间位置 `in` 子串匹配！）；
      4. 前缀匹配若所有命中行指向同一个会话名 `name`（例如同一会话同时登记了短码与完整 UUID），
         收敛采信该唯一 `name`；唯有命中 `>= 2` 个**不同 `name`** 时才触发**歧义熔断**
         （`registry_status="ambiguous"`，`registry_match=None`，在 `registry_conflicts` 中列出全部冲突项，
         按身份未核处置）。
    """
    results = probe(env)
    hit = [r for r in results if r["value"]]
    verdict = {
        "channels": results,
        "hit": hit[0] if hit else None,
        "registry_match": None,
        "registry_status": None,
        "registry_conflicts": [],
        "registry_rows": None,
    }
    if registry is not None:
        verdict["registry_rows"] = len(registry)
        verdict["registry_status"] = "no"
        if hit:
            sid_norm = norm(hit[0]["value"])
            exact = _dedupe_matches([(c, n) for c, n in registry if norm(c) == sid_norm])
            exact_names = {item["name"] for item in exact}
            if len(exact_names) == 1:
                verdict["registry_match"] = exact[0]
                verdict["registry_status"] = "yes"
            elif len(exact_names) >= 2:
                verdict["registry_status"] = "ambiguous"
                verdict["registry_conflicts"] = exact
            elif len(sid_norm) >= 8:
                prefix_hits = _dedupe_matches([
                    (c, n) for c, n in registry
                    if len(norm(c)) >= 8 and (sid_norm.startswith(norm(c)) or norm(c).startswith(sid_norm))
                ])
                distinct_names = {item["name"] for item in prefix_hits}
                if len(distinct_names) == 1:
                    verdict["registry_match"] = prefix_hits[0]
                    verdict["registry_status"] = "yes"
                elif len(distinct_names) >= 2:
                    verdict["registry_status"] = "ambiguous"
                    verdict["registry_conflicts"] = prefix_hits
    return verdict


def human(v):
    lines = ["== 会话标识探测 =="]
    for r in v["channels"]:
        mark = "[v]" if r["value"] else "[ ]"
        val = r["value"] if r["value"] else "none"
        lines.append(f"  {mark} {r['channel']:<22} ({r['host']:<14} {r['status']}) = {val}")
    if v["hit"]:
        lines.append(f"本会话标识：{v['hit']['value']}（通道 {v['hit']['channel']}）")
    else:
        lines.append("本会话标识：none —— 所有候选通道均无值；按「身份未核」处置（勿沿用署名）")
    if v["registry_rows"] is not None:
        if v["registry_status"] == "yes" and v["registry_match"]:
            m = v["registry_match"]
            lines.append(f"注册表对照：命中 → {m['name']}（编码 {m['code']}）")
        elif v["registry_status"] == "ambiguous":
            conflict_desc = "、".join(f"{c['name']}({c['code']})" for c in v["registry_conflicts"])
            lines.append(f"注册表对照：歧义熔断（命中 {len(v['registry_conflicts'])} 条：{conflict_desc}）——按「身份未核」处置")
        else:
            lines.append(f"注册表对照：未命中（表内 {v['registry_rows']} 行）——标注「身份未核」并上报")
    return "\n".join(lines)


def render_kv(v):
    """默认 `KEY=VALUE` 行格式（保持向下兼容，歧义时输出 `REGISTRY_MATCH=ambiguous` + 冲突列）。"""
    lines = []
    for r in v["channels"]:
        lines.append(f"{r['channel']}={r['value'] or ''}")
    if v["hit"]:
        lines.append(f"SESSION_ID={v['hit']['value']}")
        lines.append(f"SESSION_CHANNEL={v['hit']['channel']}")
    if v["registry_rows"] is not None:
        if v["registry_status"] == "yes" and v["registry_match"]:
            lines.append(f"REGISTRY_MATCH=yes:{v['registry_match']['name']}")
        elif v["registry_status"] == "ambiguous":
            lines.append("REGISTRY_MATCH=ambiguous")
            names = ",".join(f"{c['name']}({c['code']})" for c in v["registry_conflicts"])
            lines.append(f"REGISTRY_CONFLICTS={names}")
        else:
            lines.append("REGISTRY_MATCH=no")
    return "\n".join(lines)


def render_json_report(v, exit_code):
    return {
        "schema": SCHEMA,
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generatedBy": GENERATED_BY,
        "channels": v["channels"],
        "hit": v["hit"],
        "registryRows": v["registry_rows"],
        "registryStatus": v["registry_status"],
        "registryMatch": v["registry_match"],
        "registryConflicts": v["registry_conflicts"],
        "exitCode": exit_code,
    }


def append_log(path, v, registry_path=None):
    """向 path 追加一行 JSONL 自查留痕（只追加、不覆盖）。成功返回 None，失败返回错误串。"""
    rec = {
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "session": v["hit"]["value"] if v.get("hit") else None,
        "channel": v["hit"]["channel"] if v.get("hit") else None,
        "registry": registry_path,
        "registry_status": v.get("registry_status"),
        "registry_match": (v.get("registry_match") or {}).get("name"),
        "rows": v.get("registry_rows"),
    }
    if v.get("registry_conflicts"):
        rec["registry_conflicts"] = v["registry_conflicts"]
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return None
    except OSError as e:
        return str(e)


def selftest():
    import tempfile

    ok = True

    def check(cond, msg):
        nonlocal ok
        if cond:
            print(f"[ok]   {msg}")
        else:
            ok = False
            print(f"[FAIL] {msg}")

    # 1. DSH_SESSION_ID 状态已更新为 已实测
    dsh_meta = [c for c in CHANNELS if c[0] == "DSH_SESSION_ID"]
    check(len(dsh_meta) == 1 and dsh_meta[0][2] == "已实测", "DSH_SESSION_ID 状态已更新为「已实测」")

    env = {"CODEBUDDY_SESSION_ID": "c0000000-0000-0000-0000-000000000001"}
    v = decide(env=env)
    check(bool(v["hit"]) and v["hit"]["value"].startswith("c000"), "通道探测：有值时命中")
    check(len(v["channels"]) == len(CHANNELS), "通道数一致")
    v2 = decide(env={})
    check(v2["hit"] is None, "通道探测：无值时 hit=None（身份未核路径）")

    sample = (
        "# 会话注册表（示例）\n\n"
        "| 会话编码 | 会话名 | 角色 |\n"
        "|---|---|---|\n"
        "| `session-c0000000-0000-4c72-9301-000000000001` | alice-开发会话 | 开发 |\n"
        "| `c0000000-0000-0000-0000-000000000002` | bob-审查会话 | 审查 |\n"
        "| `deadbeef-1111` | carol-前缀A | 开发 |\n"
        "| `deadbeef-2222` | dave-前缀B | 审查 |\n"
    )
    with tempfile.TemporaryDirectory() as td:
        reg_file = os.path.join(td, "registry.md")
        with open(reg_file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(sample)

        rows = load_registry(reg_file)
        check(rows is not None and len(rows) == 4, f"注册表解析：4 行（实得 {0 if rows is None else len(rows)}）")

        # 变异 1：双侧 session- 前缀剥离命中（环境变量不带 session-，表里带 session-，或反之）
        v_strip_1 = decide(
            env={"DSH_SESSION_ID": "c0000000-0000-4c72-9301-000000000001"},
            registry=rows,
        )
        v_strip_2 = decide(
            env={"DSH_SESSION_ID": "session-c0000000"},
            registry=[("c0000000-0000-4c72-9301-000000000001", "alice-开发会话")],
        )
        check(
            v_strip_1["registry_status"] == "yes"
            and v_strip_1["registry_match"]["name"] == "alice-开发会话"
            and v_strip_2["registry_status"] == "yes"
            and v_strip_2["registry_match"]["name"] == "alice-开发会话",
            "双侧 session- 剥前缀严格匹配命中",
        )

        # 变异 2：中间子串严禁命中（防短码双向子串劫持）
        v_mid_sub = decide(env={"DSH_SESSION_ID": "0000-4c72-9301"}, registry=rows)
        check(
            v_mid_sub["registry_match"] is None and v_mid_sub["registry_status"] == "no",
            "防身份劫持：UUID 中间子串 0000-4c72-9301 严禁命中",
        )

        # 变异 3：多行前缀歧义熔断（deadbeef 同时是 deadbeef-1111 与 deadbeef-2222 的 8 位前缀）
        v_ambig = decide(env={"DSH_SESSION_ID": "session-deadbeef"}, registry=rows)
        kv_ambig = render_kv(v_ambig)
        check(
            v_ambig["registry_status"] == "ambiguous"
            and v_ambig["registry_match"] is None
            and len(v_ambig["registry_conflicts"]) == 2
            and "REGISTRY_MATCH=ambiguous" in kv_ambig,
            "多行前缀冲突触发歧义熔断（REGISTRY_MATCH=ambiguous，拒绝任选第一行）",
        )

        # 变异 3b：同名会话同时登记了短码与完整 UUID（name 完全相同）→ 去重收敛为唯一 name，不误报 ambiguous
        same_name_rows = list(rows) + [("c0000000", "alice-开发会话")]
        v_same_name = decide(env={"DSH_SESSION_ID": "session-c0000000-0000-4c72"}, registry=same_name_rows)
        check(
            v_same_name["registry_status"] == "yes"
            and v_same_name["registry_match"] is not None
            and v_same_name["registry_match"]["name"] == "alice-开发会话"
            and v_same_name["registry_conflicts"] == [],
            "同名长短码双登记收敛为唯一会话名（不误判 ambiguous）",
        )

        # 未命中与缺失路径
        v4 = decide(env={"CODEBUDDY_SESSION_ID": "c0000000-0000-0000-0000-000000000099"}, registry=rows)
        check(v4["registry_match"] is None and v4["registry_status"] == "no", "注册表对照：未命中正确返回 no")
        check(load_registry(reg_file + ".missing") is None, "注册表缺失：返回 None")

        # 日志追加与 argparse 参数错位拦截
        lp = os.path.join(td, "checks.jsonl")
        e1 = append_log(lp, v_strip_1, registry_path="<reg>")
        with open(lp, encoding="utf-8") as f:
            loglines = f.read().strip().splitlines()
        rec = json.loads(loglines[0]) if loglines else {}
        check(e1 is None and len(loglines) == 1, "append_log：写入恰一行")
        check(
            str(rec.get("session", "")).startswith("c000")
            and rec.get("registry_match") == "alice-开发会话"
            and rec.get("ts"),
            "append_log：字段正确（session/registry_match/ts）",
        )
        e2 = append_log(os.path.join(td, "no-such-dir", "x.jsonl"), v_strip_1)
        check(isinstance(e2, str) and bool(e2), "append_log：不可写路径 → 返回错误串")

        # 验证 main(argv) 签名与其余脚本一致（不吞首参数）且未知参数返退出码 2
        import contextlib
        import io

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            bad_code = main(["--unknown-flag"])
        check(bad_code == 2, f"argparse 未知参数返回退出码 2（实得 {bad_code}）")
        json_buf = io.StringIO()
        with contextlib.redirect_stdout(json_buf):
            rc_json_arg = main(["--json"])
        try:
            parsed_cli = json.loads(json_buf.getvalue())
            main_sig_ok = (parsed_cli.get("schema") == SCHEMA and rc_json_arg in (0, 3))
        except ValueError:
            main_sig_ok = False
        check(main_sig_ok, "main(['--json']) 首参数不丢失，直接输出合法 JSON")

    print("== selftest", "PASS" if ok else "FAIL", "==")
    return 0 if ok else 1


def build_parser():
    parser = argparse.ArgumentParser(
        prog="session_id_probe.py",
        description="会话标识探测 +（可选）会话注册表严格前缀对照。",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--human", action="store_true", help="输出人话可读摘要")
    mode_group.add_argument("--json", action="store_true", help="输出结构化 JSON 报告")
    parser.add_argument("--registry", default=None, metavar="FILE", help="会话注册表 Markdown 文件路径")
    parser.add_argument("--log", default=None, metavar="FILE", help="追加一行 JSONL 自查留痕的目标文件")
    parser.add_argument("--selftest", action="store_true", help="运行内置自检用例")
    return parser


def main(argv=None):
    _force_utf8_streams()
    arg_list = sys.argv[1:] if argv is None else list(argv)
    parser = build_parser()
    try:
        args = parser.parse_args(arg_list)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    if args.selftest:
        return selftest()

    registry = None
    if args.registry is not None:
        if args.registry.startswith("-"):
            print(f"用法错误：--registry 需要文件路径（收到选项 {args.registry!r}）", file=sys.stderr)
            return 2
        registry = load_registry(args.registry)
        if registry is None:
            print(f"错误：注册表读不出（{args.registry}）", file=sys.stderr)
            return 1
        if not registry:
            print(f"错误：注册表解析为空（{args.registry}）——检查表格格式", file=sys.stderr)
            return 1

    if args.log is not None and args.log.startswith("-"):
        print(f"用法错误：--log 需要文件路径（收到选项 {args.log!r}）", file=sys.stderr)
        return 2

    v = decide(registry=registry)
    exit_code = 0 if v["hit"] else 3

    if args.log:
        err = append_log(args.log, v, registry_path=args.registry)
        if err:
            print(f"错误：--log 写不出（{args.log}）：{err}", file=sys.stderr)
            return 1

    if args.json:
        print(json.dumps(render_json_report(v, exit_code), ensure_ascii=False, indent=2))
    elif args.human:
        print(human(v))
    else:
        print(render_kv(v))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
