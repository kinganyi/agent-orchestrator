#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档生命周期检查 · 判据 A/B/C（v3.0.0）

治的病：文档增殖——每轮工作产出一份新文档，最后没人知道该信哪份。

三区模型（本脚本据此判）：

    <docs>/                  投影区（活文档，恒定数量，只更新不新建）
    <docs>/archive/YYYY-MM/  事件区（记录，无限增长，天然归档）

判据：
  A  投影区 .md 数量 ≤ --max-projections（默认 15）
  B  投影区文件名禁止版本后缀：v<N> / 复核<N> / -YYYYMMDD
     （根级出现版本后缀 = 你在新建事件，把它挪进 archive/）
  C  投影区每篇必须带 as-of 行：`as-of <ISO 时间>` 或 `as-of：...`
     且（给了 --max-age-days 时）不得早于 N 天（支持 Z 与 ±HH:MM 时区偏移精确换算）

退出码：0 = 全绿（或仅 YELLOW 告警）；1 = 有 RED；2 = 用法错误/目录不可读；3 = 自检未通过
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import io
import json
import os
import re
import shutil
import sys
import tempfile

# ── 判据 B 的版本后缀模式 ────────────────────────────────────────────────
VERSION_SUFFIX_RE = re.compile(
    r"(?:^|[-_·．.\s])"
    r"(?:"
    r"[vV]\d+(?:[.\-]\d+)*"          # v1, v2.0, v2-1
    r"|[fF][iI][nN][aA][lL](?:[\-_]?\d+)?"  # final, FINAL2, final-1
    r"|复核[\-_]?\d+"                 # 复核2, 复核-2
    r"|\d{8}"                        # -20261023
    r"|\d{4}-\d{2}-\d{2}"            # -2026-10-23
    r")"
    r"(?=$|[-_·．.]|\s)"
)

# ── 判据 C 的时刻标记模式（支持尾随 Z 或 ±HH:MM / ±HHMM 时区偏移） ────────
_ASOF_MARKER = r"(?:as[\-_\s]?of|读数时刻|数据时刻|复核时刻|实测于|生成时刻)"
_ASOF_LEAD = _ASOF_MARKER + r"\*{0,2}\s*[:：]?\s*\*{0,2}\s*"
_TZ_TAIL = r"(?:[Zz]|[+-]\d{2}:?\d{2})?"
ASOF_RE = re.compile(
    _ASOF_LEAD + r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?" + _TZ_TAIL + r")"
    r"|" + _ASOF_LEAD + r"(\d{4}-\d{2}-\d{2})",
    re.IGNORECASE,
)

_TZ_OFFSET_RE = re.compile(r"([Zz]|[+-]\d{2}:?\d{2})$")

ARCHIVE_DIR = "archive"


def _force_utf8_streams():
    """把 stdout/stderr 固定成 UTF-8，防止 Windows GBK 管道打印 ✓/✗ 抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


class Finding(object):
    """一条判据发现。level: OK / RED / YELLOW。"""

    def __init__(self, judge, level, path, message):
        self.judge = judge
        self.level = level
        self.path = path
        self.message = message

    def to_json(self):
        return {
            "judge": self.judge,
            "level": self.level,
            "path": self.path,
            "message": self.message,
        }


def _read_head(path, limit=4000):
    """读文件头部（as-of 通常在前几行）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _is_archive_path(rel):
    return rel.split(os.sep)[0] == ARCHIVE_DIR or rel.split("/")[0] == ARCHIVE_DIR


def _parse_asof_timestamp(raw):
    """解析捕获到的时间戳字符串。

    返回 `(dt, is_aware)`：
      - 带 `Z` 或 `±HH:MM` / `±HHMM` 时，返回换算到 UTC 的 aware datetime（`is_aware=True`）；
      - 不带时区时，返回本地语义的 naive datetime（`is_aware=False`）。
    """
    text = raw.strip()
    if len(text) <= 10:
        return _dt.datetime.strptime(text, "%Y-%m-%d"), False

    tz_match = _TZ_OFFSET_RE.search(text)
    tz_info = None
    if tz_match:
        tz_token = tz_match.group(1)
        text = text[: tz_match.start()]
        if tz_token in ("Z", "z"):
            tz_info = _dt.timezone.utc
        else:
            clean_tz = tz_token.replace(":", "")
            sign = 1 if clean_tz[0] == "+" else -1
            hours = int(clean_tz[1:3])
            minutes = int(clean_tz[3:5])
            tz_info = _dt.timezone(_dt.timedelta(minutes=sign * (hours * 60 + minutes)))

    body = text.replace("T", " ").replace("t", " ")
    fmt = "%Y-%m-%d %H:%M:%S" if body.count(":") == 2 else "%Y-%m-%d %H:%M"
    dt_val = _dt.datetime.strptime(body, fmt)
    if tz_info is not None:
        return dt_val.replace(tzinfo=tz_info).astimezone(_dt.timezone.utc), True
    return dt_val, False


def _age_days(when, is_aware, now):
    """计算 `now - when` 的天数差，消除 ±8 小时跨天误差。

    - 若 `when` 带时区（已转为 UTC aware）：将 `now` 也对齐到 UTC aware（若 `now` 未给则取此刻 UTC，
      若调用方显式传了 naive `now` 测试基准则按本地时区换算到 UTC）；
    - 若 `when` 不带时区（naive 本地时间）：将 `now` 对齐到本地 naive 进行比较。
    """
    if is_aware:
        if now is None:
            ref_utc = _dt.datetime.now(_dt.timezone.utc)
        elif now.tzinfo is not None:
            ref_utc = now.astimezone(_dt.timezone.utc)
        else:
            ref_utc = now.astimezone().astimezone(_dt.timezone.utc)
        return (ref_utc - when).total_seconds() / 86400.0

    if now is None:
        ref_local = _dt.datetime.now()
    elif now.tzinfo is not None:
        ref_local = now.astimezone().replace(tzinfo=None)
    else:
        ref_local = now
    return (ref_local - when).total_seconds() / 86400.0


def scan(docs_root):
    """扫描投影区（docs_root 顶层，不含 archive/）。"""
    projections, events = [], []
    if not os.path.isdir(docs_root):
        raise SystemExit("目录不可读：%s" % docs_root)
    for name in sorted(os.listdir(docs_root)):
        p = os.path.join(docs_root, name)
        if os.path.isdir(p):
            if name == ARCHIVE_DIR:
                events.append(name + os.sep)
            continue
        if not name.lower().endswith(".md"):
            continue
        projections.append(name)
    return projections, events


def judge_a(projections, max_projections):
    """判据 A：投影区数量上限。"""
    out = []
    n = len(projections)
    if n > max_projections:
        out.append(
            Finding(
                "A",
                "RED",
                ".",
                "投影区有 %d 篇，超过上限 %d —— 超出说明有事件被写成了投影。"
                "请把历史记录挪进 archive/YYYY-MM/，或合并重复主题。" % (n, max_projections),
            )
        )
    else:
        out.append(
            Finding("A", "OK", ".", "投影区 %d 篇（上限 %d）" % (n, max_projections))
        )
    return out


def judge_b(projections):
    """判据 B：投影区禁止版本后缀。"""
    out = []
    bad = [name for name in projections if VERSION_SUFFIX_RE.search(name[: -len(".md")])]
    for name in bad:
        out.append(
            Finding(
                "B",
                "RED",
                name,
                "投影区文档带版本后缀 —— 这通常意味着你在新建一份事件而不是更新投影。"
                "处理：① 若要它当投影，去掉版本后缀并合并进同名文档；"
                "② 若它是记录，挪进 archive/YYYY-MM/。",
            )
        )
    if not bad:
        out.append(Finding("B", "OK", ".", "投影区无版本后缀"))
    return out


def judge_c(projections, docs_root, max_age_days=None, now=None):
    """判据 C：投影必须带合法 as-of；可选查是否过期。"""
    out = []
    missing, invalid, stale = [], [], []
    for name in projections:
        head = _read_head(os.path.join(docs_root, name))
        m = ASOF_RE.search(head)
        if not m:
            missing.append(name)
            continue
        raw = m.group(1) or m.group(2)
        try:
            when, is_aware = _parse_asof_timestamp(raw)
        except ValueError:
            invalid.append((name, raw))
            continue
        if max_age_days is not None:
            age_float = _age_days(when, is_aware, now)
            if age_float > float(max_age_days):
                stale.append((name, raw, "%d 天前，超过 %d 天" % (int(age_float), max_age_days)))

    for name in missing:
        out.append(
            Finding(
                "C",
                "RED",
                name,
                "投影区文档缺 as-of 行 —— 它的权威性来自「现在是这样」，"
                "不标时刻就无法判断它对应哪一刻。请在文首加一行："
                "`> **as-of**：YYYY-MM-DDTHH:MM+08:00 · 依据 <commit 或树>`",
            )
        )
    for name, raw in invalid:
        out.append(
            Finding(
                "C",
                "RED",
                name,
                "as-of 时间戳格式非法或无法解析（%s）——请修正为合法的 ISO 8601 时间（如 2026-11-23T00:30+08:00）" % raw,
            )
        )
    for name, raw, why in stale:
        out.append(Finding("C", "YELLOW", name, "as-of 已过期（%s，%s）" % (raw, why)))
    if not missing and not invalid and not stale:
        out.append(Finding("C", "OK", ".", "投影区 as-of 齐全%s" % (
            "" if max_age_days is None else "且未过期")))
    return out


def run(docs_root, max_projections=15, max_age_days=None, now=None):
    projections, events = scan(docs_root)
    findings = []
    findings += judge_a(projections, max_projections)
    findings += judge_b(projections)
    findings += judge_c(projections, docs_root, max_age_days=max_age_days, now=now)
    return {
        "docs_root": os.path.abspath(docs_root),
        "projections": len(projections),
        "events_zones": events,
        "max_projections": max_projections,
        "findings": findings,
    }


# ── 自检（变异自证 + CLI 端到端渲染验证） ────────────────────────────────
FIXTURE_OK = {
    "00-总纲.md": "# 总纲\n\n> **as-of**：2026-11-23T00:30+08:00 · 依据 bb3682a\n",
    "01-现状.md": "# 现状\n\n> **as-of**：2026-11-22T16:30Z\n",
    "02-架构.md": "# 架构\n\nas-of: 2026-11-23T00:30\n",
}


def _mk(root, files):
    os.makedirs(root, exist_ok=True)
    for name, body in files.items():
        p = os.path.join(root, name)
        if os.path.dirname(p):
            os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
    return root


def _levels(report):
    return {f.judge: f.level for f in report["findings"]}


def selftest():
    """三步：对照组绿 → 变异必红 → 还原后绿 + CLI 文本/JSON 端到端渲染自证。"""
    tmp = tempfile.mkdtemp(prefix="doc-lifecycle-")
    cases = []

    def case(name, files, expect_judge, expect_level, **kw):
        root = _mk(os.path.join(tmp, name), files)
        rep = run(root, **kw)
        lv = _levels(rep)
        got = lv.get(expect_judge, "MISSING")
        kase_ok = (got == expect_level)
        cases.append((name, expect_judge, expect_level, got, kase_ok))
        return rep

    now_utc = _dt.datetime(2026, 11, 22, 17, 0, 0, tzinfo=_dt.timezone.utc)

    # 对照组：三篇都合规（含 +08:00、Z 与本地时间）→ A/B/C 全 OK
    case("control-ok", FIXTURE_OK, "A", "OK", now=now_utc)
    case("control-ok-b", FIXTURE_OK, "B", "OK", now=now_utc)
    case("control-ok-c", FIXTURE_OK, "C", "OK", now=now_utc)

    # 变异 A：投影超上限（16 篇）
    many = {"%02d-文档.md" % i: "# x\n\nas-of: 2026-11-23T00:00\n" for i in range(16)}
    case("mutant-A", many, "A", "RED", now=now_utc, max_projections=15)

    # 变异 B：根级出现版本后缀
    ver = dict(FIXTURE_OK)
    ver["03-架构-v2.md"] = "# x\n\nas-of: 2026-11-23T00:00\n"
    case("mutant-B", ver, "B", "RED", now=now_utc)

    # 变异 B2：复核2 后缀
    ver2 = dict(FIXTURE_OK)
    ver2["04-审查-复核2.md"] = "# x\n\nas-of: 2026-11-23T00:00\n"
    case("mutant-B2", ver2, "B", "RED", now=now_utc)

    # 变异 B3：final / FINAL2 后缀必判 RED，且正常词 finalize.md 不误伤
    ver_final = dict(FIXTURE_OK)
    ver_final["03-架构-final.md"] = "# x\n\nas-of: 2026-11-23T00:00\n"
    ver_final["report_FINAL2.md"] = "# x\n\nas-of: 2026-11-23T00:00\n"
    rep_final = case("mutant-B-final", ver_final, "B", "RED", now=now_utc)
    ver_finalize = dict(FIXTURE_OK)
    ver_finalize["finalize.md"] = "# x\n\nas-of: 2026-11-23T00:00\n"
    rep_finalize = run(_mk(os.path.join(tmp, "control-finalize"), ver_finalize), now=now_utc)
    final_boundary_ok = (
        len([f for f in rep_final["findings"] if f.judge == "B" and f.level == "RED"]) == 2
        and _levels(rep_finalize).get("B") == "OK"
    )
    cases.append(("final-boundary", "B", "RED=2/OK", "OK" if final_boundary_ok else "FAIL", final_boundary_ok))

    # 变异 C：缺 as-of
    noas = dict(FIXTURE_OK)
    noas["05-无时刻.md"] = "# 没有 as-of 的一篇\n\n正文\n"
    case("mutant-C", noas, "C", "RED", now=now_utc)

    # 变异 C-bad-ts：非法时间戳（如 +25:00 或 02-30）必须判 RED（EXIT 1）而非 YELLOW
    bad_ts = dict(FIXTURE_OK)
    bad_ts["05-损坏时刻.md"] = "# 坏时刻\n\nas-of: 2026-12-08T10:00+25:00\n"
    case("mutant-C-bad-ts", bad_ts, "C", "RED", now=now_utc)

    # 变异 C2：as-of 过期
    old = dict(FIXTURE_OK)
    old["06-旧文档.md"] = "# 旧\n\nas-of: 2026-01-01T00:00Z\n"
    rep = run(_mk(os.path.join(tmp, "mutant-C2"), old), now=now_utc, max_age_days=30)
    c2 = [f for f in rep["findings"] if f.judge == "C" and f.level == "YELLOW"]
    cases.append(("mutant-C2", "C", "YELLOW", "YELLOW" if c2 else "OK", bool(c2)))

    # 变异 C3：时区偏移跨天精确换算（2026-11-22T23:30+08:00 = 15:30Z，距 17:00Z 仅 1.5 小时，不超过 1 天；
    #          而 2026-11-21T22:00+08:00 = 14:00Z，距 22 日 17:00Z 已 27 小时 > 1 天 → 必报 YELLOW）
    tz_docs = {
        "fresh-tz.md": "# fresh\n\nas-of: 2026-11-22T23:30+08:00\n",
    }
    rep_tz_fresh = run(_mk(os.path.join(tmp, "tz-fresh"), tz_docs), now=now_utc, max_age_days=1)
    tz_stale_docs = {
        "stale-tz.md": "# stale\n\nas-of: 2026-11-21T22:00+08:00\n",
    }
    rep_tz_stale = run(_mk(os.path.join(tmp, "tz-stale"), tz_stale_docs), now=now_utc, max_age_days=1)
    tz_ok = (
        not [f for f in rep_tz_fresh["findings"] if f.level == "YELLOW"]
        and bool([f for f in rep_tz_stale["findings"] if f.level == "YELLOW"])
    )
    cases.append(("timezone-offset", "C", "精确换算", "OK" if tz_ok else "FAIL", tz_ok))

    # 变异 C4：标记族
    fam = {
        "a.md": "# a\n\n> **读数时刻**：2026-11-23T00:30+08:00\n",
        "b.md": "# b\n\n读数时刻 2026-11-23 00:30\n",
        "c.md": "# c\n\n> **复核时刻**：2026-11-23T00:30+08:00\n",
        "d.md": "# d\n\n实测于 2026-11-23T00:30Z\n",
        "e.md": "# e\n\n> **as-of**：2026-11-23T00:30+08:00\n",
    }
    rep = run(_mk(os.path.join(tmp, "marker-family"), fam), now=now_utc)
    c4 = [f for f in rep["findings"] if f.judge == "C" and f.level == "RED"]
    cases.append(("marker-family", "C", "全 5 篇认到", "缺 %d 篇" % len(c4), not c4))

    # 还原后必须绿
    case("restore-ok", FIXTURE_OK, "C", "OK", now=now_utc)

    # archive/ 里的文件不该被算进投影
    arc = dict(FIXTURE_OK)
    arc["archive/2026-11/99-旧报告-20261120.md"] = "# 报告\n"
    rep = run(_mk(os.path.join(tmp, "archive-ignored"), arc), now=now_utc)
    arc_ok = rep["projections"] == len(FIXTURE_OK)
    cases.append(("archive-ignored", "A", "投影数=%d" % len(FIXTURE_OK),
                  "投影数=%d" % rep["projections"], arc_ok))

    # CLI 端到端测试 1：main(["--docs", ...]) 默认人话与 --human 输出（含 ✓ 符号不崩）
    cli_dir = os.path.join(tmp, "control-ok")
    buf_human = io.StringIO()
    with contextlib.redirect_stdout(buf_human):
        rc_human = main(["--docs", cli_dir, "--human"])
    human_out = buf_human.getvalue()
    cli_human_ok = (rc_human == 0 and "✓ [A]" in human_out and "结论：通过" in human_out)
    cases.append(("cli-human-e2e", "CLI", "EXIT 0+✓", "rc=%d" % rc_human, cli_human_ok))

    # CLI 端到端测试 2：main(["--docs", ..., "--json"]) JSON 序列化与反序列化（Bug-2 回归）
    buf_json = io.StringIO()
    with contextlib.redirect_stdout(buf_json):
        rc_json = main(["--docs", cli_dir, "--json"])
    try:
        parsed_json = json.loads(buf_json.getvalue())
        cli_json_ok = (
            rc_json == 0
            and parsed_json.get("status") == "OK"
            and isinstance(parsed_json.get("findings"), list)
            and all(isinstance(item, dict) and "judge" in item for item in parsed_json["findings"])
        )
    except ValueError:
        cli_json_ok = False
    cases.append(("cli-json-e2e", "CLI", "JSON合法", "OK" if cli_json_ok else "FAIL", cli_json_ok))

    # CLI 端到端测试 3：main(["--dir", ...]) 别名双兼容 + 非法时间戳返 EXIT 1
    buf_dir = io.StringIO()
    with contextlib.redirect_stdout(buf_dir):
        rc_dir = main(["--dir", cli_dir, "--human"])
    bad_ts_dir = os.path.join(tmp, "mutant-C-bad-ts")
    buf_bad_ts = io.StringIO()
    with contextlib.redirect_stdout(buf_bad_ts):
        rc_bad_ts = main(["--dir", bad_ts_dir, "--json"])
    cli_dir_ok = (rc_dir == 0 and "结论：通过" in buf_dir.getvalue() and rc_bad_ts == 1)
    cases.append(("cli-dir-alias", "CLI", "dir=0/bad=1", "rc=%d/%d" % (rc_dir, rc_bad_ts), cli_dir_ok))

    ok = all(c[4] for c in cases)
    print("自检（变异自证 + CLI 端到端）%s" % ("通过" if ok else "失败"))
    for name, judge, want, got, k in cases:
        print("  %-18s 判据 %-3s 期望 %-10s 实得 %-10s %s"
              % (name, judge, want, got, "OK" if k else "FAIL"))
    try:
        shutil.rmtree(tmp, ignore_errors=True)
    except OSError:
        pass
    return 0 if ok else 3


def main(argv=None):
    _force_utf8_streams()
    ap = argparse.ArgumentParser(
        description="文档生命周期检查（判据 A/B/C）")
    ap.add_argument("--docs", "--dir", dest="docs", default=".",
                    help="文档目录（别名 --dir；投影区在顶层，事件区在 archive/ 下）")
    ap.add_argument("--max-projections", type=int, default=15,
                    help="投影区数量上限（默认 15）")
    ap.add_argument("--max-age-days", type=int, default=None,
                    help="as-of 最大允许天数；超过记 YELLOW")
    mode_group = ap.add_mutually_exclusive_group()
    mode_group.add_argument("--json", action="store_true", help="输出结构化 JSON")
    mode_group.add_argument("--human", action="store_true", help="输出人话摘要（缺省行为，幂等开关）")
    ap.add_argument("--quiet", action="store_true", help="只输出红项与黄项")
    ap.add_argument("--selftest", action="store_true", help="跑变异自证与 CLI 端到端自检（不读外部目录）")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    if not os.path.isdir(args.docs):
        print("目录不可读：%s" % args.docs, file=sys.stderr)
        return 2

    try:
        report = run(args.docs,
                     max_projections=args.max_projections,
                     max_age_days=args.max_age_days)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print("检查失败：%s" % exc, file=sys.stderr)
        return 2

    reds = [f for f in report["findings"] if f.level == "RED"]
    yellows = [f for f in report["findings"] if f.level == "YELLOW"]

    if args.json:
        json_report = dict(report)
        json_report["findings"] = [f.to_json() for f in report["findings"]]
        json_report["red"] = len(reds)
        json_report["yellow"] = len(yellows)
        json_report["status"] = "RED" if reds else ("YELLOW" if yellows else "OK")
        print(json.dumps(json_report, ensure_ascii=False, indent=2))
    else:
        print("文档生命周期检查 · %s" % report["docs_root"])
        print("  投影区 %d 篇（上限 %d）· 事件区 %s"
              % (report["projections"], report["max_projections"],
                 ", ".join(report["events_zones"]) or "（无 archive/）"))
        print("")
        for f in report["findings"]:
            if args.quiet and f.level == "OK":
                continue
            mark = {"OK": "✓", "RED": "✗", "YELLOW": "!"}.get(f.level, "?")
            print("  %s [%s] %s" % (mark, f.judge, f.path))
            print("      %s" % f.message)
        print("")
        print("  结论：%s（红 %d / 黄 %d）"
              % ("不通过" if reds else ("有告警" if yellows else "通过"),
                 len(reds), len(yellows)))

    return 1 if reds else 0


if __name__ == "__main__":
    sys.exit(main())
