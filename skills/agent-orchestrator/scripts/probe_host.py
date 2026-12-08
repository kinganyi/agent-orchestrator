#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""宿主探测（D1/D2/D3/D5）+ 插件边界合并 → 一份可部署的边界报告（v3.0.0）。

这是技能 `agent-orchestrator` 侧的唯一探测入口。技能是跨宿主可移植物，
不假设任何插件存在——在没有插件的宿主上，能力判定靠本脚本；在有插件的宿主上，脚本读取
宿主插件写出的 `<home>/logs/collab-ops/boundary.json` 并合并（D4 事件拦截面只能由插件自报）。

产物口径（设计 §5.3）：
  - **stdout = 一份 JSON**，结构与插件侧 `boundary.json` 同 schema（`collab-ops/boundary@1`），
    额外带一个 `selfCheck` 段（I6 自校验的逐条结果）；`--json` 为幂等开关；
  - `--human` 把**人话段**（固定四行）打到 **stderr**，不污染 JSON 管道；
  - 默认**不写任何文件**；要落盘显式给 `--out <file>`（禁止指向插件自报落点 `boundary.json`）。

退出码契约（严格三值 `0 / 1 / 3`）：
  0 = 探测完成（报告自带 `selfCheck.ok`：为 false 表示探测脚本自身有问题）；
  1 = 用法错误（参数不认 / `--home` 不存在 / `--out` 指向插件自报 `boundary.json`）；
  3 = 探测彻底跑不动（家目录解析失败或 `--out` 写入 IO 错误）。

只依赖标准库。Python 3.8+。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import struct
import sys
from typing import Mapping

SCHEMA = "collab-ops/boundary@1"
GENERATOR = "agent-orchestrator/probe_host.py"
PROBE_GENERATOR_PREFIXES = (
    "agent-orchestrator/probe_host",
    "multi-agent-collaboration-anyi/probe_host",
)
TIERS = ["L0", "L1", "L2", "L3a", "L3b"]
HOSTS = ["dsh", "workbuddy", "generic"]
TOOL_EVIDENCE = ["memory", "skill_manage", "dtodo", "memory_suggest", "memory_review_status"]
HOST_VERSION_SOURCES = ("app-asar", "profiles-anchor", "plugin-report", "unknown")
FIXED_EVIDENCE = ["hook.tools/pre-execute", "service.agentTeams", "shell.pwsh", "skillctl"]
PLUGIN_REPORTED_EVIDENCE = ["hook.tools/pre-execute", "service.agentTeams"]
EVIDENCE_UNKNOWN = "unknown"
WRITE_SCOPE_GATE_MODES = ("off", "warn", "enforce")
WRITE_SCOPE_GATE_ABSENT = "absent"
PLUGIN_ID = "dsh-hive"
PLUGIN_SCHEMA_RELATIVE = ("plugins", "dsh-hive", "src", "config", "schema.ts")
WRITE_SCOPE_GATE_KEY = "writeScopeGate"
WRITE_SCOPE_GATE_DECL = re.compile(r"writeScopeGate\s*:\s*\{[^\n]*?defaultValue\s*:\s*'([^']+)'")
MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000
FUTURE_TOLERANCE_MS = 5 * 60 * 1000
BOUNDARY_RELATIVE = os.path.join("logs", "collab-ops", "boundary.json")

DEG_NO_ENFORCEMENT = "未检测到强制层（hook.tools/pre-execute 不可用）：写作用域只作建议，按 L3a 行动"
DEG_BAD_SCHEMA = "boundary.json 的 schema 不匹配或 JSON 损坏：不做兼容解析，本次按 generic 处理"
DEG_STALE = "边界报告已超期（> 7 天）：强制面降为 unknown，需重跑一次探测"
DEG_STALE_VERSION = "宿主版本取自超期报告（> 7 天）：该值可能已经变了，先重跑一次探测再引用"
DEG_FUTURE = "边界报告的时间戳来自未来（时钟偏移？）：有效期判据失效，按超期同档处置（强制面降为 unknown，需重跑一次探测）"
DEG_CONTRADICTION = "探测结果自相矛盾：取保守值（强制面按不可用处理），矛盾逐条列在 unknowns 里"
DEG_WORKBUDDY = "宿主 workbuddy：引擎 hooks 透传（2026-10-11 实测可 deny），本部署未挂拦截点 → 强制面按 L3a 行动；配具名门并实测后限范围内 L3b"
DEG_GENERIC = "未识别宿主或强制层不可用：按 generic 处置，只提供单 Agent + 清单式推进"
MSG_CAPABILITY_MISMATCH = "插件报告自报的 capability 与宿主天花板不符：按宿主身份推导值定级，报告值不采信"
MSG_PROBE_SELF_OUTPUT = "边界报告路径被探针历史输出占用（非插件自报）：已忽略，强制面按 unknown 处理"

LOWER_TIER_ADVICE = {
    "L2": "建议动作：按 L2 行动——用宿主自带的任务板 / 子代理派活，写作用域只作建议。",
    "L1": "建议动作：按 L1 行动——用文件当任务板（约定 docs/tasks.md）推进，写作用域只作建议。",
    "L0": "建议动作：按 L0 行动——单 Agent + 清单式推进，不承诺多 Agent。",
}

USAGE = "用法：python probe_host.py [--home <dir>] [--cwd <dir>] [--out <file>] [--human] [--json]"

WORKBUDDY_SIGNATURES = [
    "USER.md", "SOUL.md", "MEMORY.md", "BOOTSTRAP.md", "AGENTS.md", "TOOLS.md",
    ".learnings", "工作空间记忆",
]
WORKBUDDY_STATIC_HOME_MARKERS = WORKBUDDY_SIGNATURES + ["skills", "config.json", "daily", "notes"]

# 活跃会话级环境变量（严禁纳入静态安装变量 CODEX_HOME）
WORKBUDDY_SESSION_ENVS = ("CODEBUDDY_SESSION_ID", "CODEBUDDY_CONFIG_DIR")
CODEX_SESSION_ENVS = ("CODEX_SANDBOX", "CODEX_THREAD_ID", "CODEX_CI")
CLAUDE_SESSION_ENVS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
DSH_SESSION_ENVS = ("DSH_SESSION_ID", "DSH_SHELL", "DSH_AGENT_ID", "DSH_HOME")


def _first_nonempty_env(env: Mapping[str, str], names: tuple[str, ...]) -> tuple[str | None, str | None]:
    """返回首个非空环境变量的 `(变量名, 去空白值)`；全空返回 `(None, None)`。"""
    for name in names:
        raw = env.get(name)
        if isinstance(raw, str) and raw.strip() != "":
            return name, raw.strip()
    return None, None


def _workbuddy_hits(root: str) -> list[str]:
    """检查单个目录下命中的 WorkBuddy 记忆体系特征项。"""
    if not root or not os.path.isdir(root):
        return []
    return [name for name in WORKBUDDY_SIGNATURES if os.path.exists(os.path.join(root, name))]


def _has_valid_static_wb_home(wb_dir: str) -> bool:
    """检查静态 `~/.workbuddy` 是否为有效家目录（排除卸载残留的空目录）。"""
    if not wb_dir or not os.path.isdir(wb_dir):
        return False
    return any(os.path.exists(os.path.join(wb_dir, name)) for name in WORKBUDDY_STATIC_HOME_MARKERS)


def _as_dict(value: object) -> dict:
    """将可能为 None 或非 dict 的 JSON 子字段窄化为安全 dict。"""
    return value if isinstance(value, dict) else {}


def _canonical_target_path(path: str) -> str:
    """对可能尚不存在的目标文件路径求规范真身（父目录 realpath + 缺失叶子段），Windows 下折叠小写。"""
    current = os.path.normpath(os.path.abspath(path))
    missing: list[str] = []
    while not os.path.exists(current):
        parent, leaf = os.path.split(current)
        if parent == current or not leaf:
            break
        missing.append(leaf)
        current = parent
    resolved = os.path.realpath(current) if os.path.exists(current) else current
    if missing:
        resolved = os.path.join(resolved, *reversed(missing))
    normalized = os.path.normpath(resolved)
    return normalized.lower() if os.name == "nt" else normalized


def resolve_host_and_home(
    explicit_home: str | None,
    cwd: str,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str, list[str], list[str]]:
    """D1 宿主标识与家目录联合判定（v3.0 四级优先级链）。

    1. 显式 `--home`（第一优先）：仅按该目录特征判定（`<home>/profiles` → dsh；
       WorkBuddy 特征 ≥3 → workbuddy；否则 generic，若命中 1~2 项记入 unknowns），
       完全屏蔽当前进程会话环境变量，确保测试夹具与显式指定场景不串味。
    2. 活跃会话环境变量（第二优先，内层优先于外层，严禁用常驻的 `CODEX_HOME`）：
       - `CODEBUDDY_SESSION_ID` / `CODEBUDDY_CONFIG_DIR` → workbuddy
       - `CODEX_SANDBOX` / `CODEX_THREAD_ID` / `CODEX_CI` 或 `CLAUDECODE` / `CLAUDE_CODE_ENTRYPOINT`
         → generic（home 取 cwd，不回落读 `~/.dsh`）
       - `DSH_SESSION_ID` / `DSH_SHELL` / `DSH_AGENT_ID` / `DSH_HOME` → dsh
    3. 工作区与用户根特征（第三优先）：在 `(cwd, dirname(cwd), ~)` 扫描 WorkBuddy 八项特征，
       某处命中 `≥3` 项 → workbuddy（仅命中 `1~2` 项时暂记提示，若最终仍落入 generic 则写入 unknowns）。
    4. 静态唯一家目录（第四优先兜底）：`~/.dsh/profiles` 与非空特征的 `~/.workbuddy` 仅一方存在判该宿主，
       双方并存保守判 generic。
    """
    notes: list[str] = []
    partial_unknowns: list[str] = []
    env = environ if environ is not None else os.environ

    # 第 1 优先级：显式 --home
    if explicit_home:
        home = os.path.abspath(explicit_home)
        if os.path.isdir(os.path.join(home, "profiles")):
            return home, "dsh", notes, []
        hits = _workbuddy_hits(home)
        if len(hits) >= 3:
            notes.append("按 WorkBuddy 记忆体系特征判为 workbuddy（命中 %s）" % "、".join(hits))
            return home, "workbuddy", notes, []
        if 1 <= len(hits) <= 2:
            partial_unknowns.append(
                "检测到部分 WorkBuddy 特征（%s，共 %d/8 项 < 3 项阈值）：未达判定门槛，保守按 generic 处置"
                % ("、".join(hits), len(hits))
            )
        notes.append("没找到 DSH 的 profiles 目录，也没找到 WorkBuddy 记忆体系特征 → generic")
        return home, "generic", notes, partial_unknowns

    user_home = os.path.expanduser("~")
    default_dsh = os.path.join(user_home, ".dsh")
    default_wb = os.path.join(user_home, ".workbuddy")

    # 第 2 优先级：活跃会话进程级环境变量（内层优先于外层）
    wb_var, _ = _first_nonempty_env(env, WORKBUDDY_SESSION_ENVS)
    if wb_var is not None:
        wb_cfg = (env.get("CODEBUDDY_CONFIG_DIR") or "").strip()
        home = os.path.abspath(wb_cfg) if wb_cfg else default_wb
        notes.append("检测到 WorkBuddy 会话环境变量（%s）→ workbuddy" % wb_var)
        return home, "workbuddy", notes, []

    codex_var, _ = _first_nonempty_env(env, CODEX_SESSION_ENVS)
    if codex_var is not None:
        notes.append("检测到 Codex CLI 会话环境变量（%s）：按 generic 处置，不回落读取 ~/.dsh" % codex_var)
        return cwd, "generic", notes, []

    claude_var, _ = _first_nonempty_env(env, CLAUDE_SESSION_ENVS)
    if claude_var is not None:
        notes.append("检测到 Claude Code 会话环境变量（%s）：按 generic 处置，不回落读取 ~/.dsh" % claude_var)
        return cwd, "generic", notes, []

    dsh_var, _ = _first_nonempty_env(env, DSH_SESSION_ENVS)
    if dsh_var is not None:
        dsh_cfg = (env.get("DSH_HOME") or "").strip()
        home = os.path.abspath(dsh_cfg) if dsh_cfg else default_dsh
        return home, "dsh", notes, []

    # 第 3 优先级：在 (cwd, dirname(cwd), user_home) 扫描 WorkBuddy 八项特征
    best_partial_hits: list[str] = []
    seen_candidates: set[str] = set()
    for candidate in (cwd, os.path.dirname(cwd), user_home):
        if not candidate:
            continue
        norm_cand = os.path.normcase(os.path.normpath(candidate))
        if norm_cand in seen_candidates:
            continue
        seen_candidates.add(norm_cand)
        hits = _workbuddy_hits(candidate)
        if len(hits) >= 3:
            home = default_wb if _has_valid_static_wb_home(default_wb) else candidate
            notes.append("按 WorkBuddy 记忆体系特征判为 workbuddy（命中 %s）" % "、".join(hits))
            return home, "workbuddy", notes, []
        if len(hits) > len(best_partial_hits):
            best_partial_hits = hits

    if 1 <= len(best_partial_hits) <= 2:
        partial_msg = (
            "检测到部分 WorkBuddy 特征（%s，共 %d/8 项 < 3 项阈值）：未达判定门槛，若无唯一静态家目录则保守按 generic 处置"
            % ("、".join(best_partial_hits), len(best_partial_hits))
        )
        notes.append(partial_msg)
        partial_unknowns.append(partial_msg)

    # 第 4 优先级：唯一有效静态家目录回落（对等校验 ~/.dsh/profiles 与非空特征的 ~/.workbuddy）
    has_dsh = os.path.isdir(os.path.join(default_dsh, "profiles"))
    has_wb = _has_valid_static_wb_home(default_wb)
    if has_dsh and not has_wb:
        return default_dsh, "dsh", notes, []
    if has_wb and not has_dsh:
        notes.append("未检测到会话环境变量，按唯一静态家目录 ~/.workbuddy 判为 workbuddy")
        return default_wb, "workbuddy", notes, []
    if has_dsh and has_wb:
        notes.append("同时存在 ~/.dsh/profiles 与 ~/.workbuddy 但无活跃会话环境变量：保守判为 generic（请传 --home 指定）")
        return cwd, "generic", notes, partial_unknowns

    notes.append("没找到 DSH 的 profiles 目录，也没找到 WorkBuddy 记忆体系特征 → generic")
    return cwd, "generic", notes, partial_unknowns


def resolve_home(explicit: str | None) -> str:
    """兼容导出：返回按优先级链解析出的家目录路径。"""
    home, _host, _notes, _partial = resolve_host_and_home(explicit, os.getcwd())
    return home


def probe_host(home: str, cwd: str) -> tuple[str, list[str]]:
    """兼容导出：给定已选定 home 与 cwd 时的目录特征判定。"""
    _resolved_home, host, notes, _partial = resolve_host_and_home(home, cwd)
    return host, notes


def probe_shell() -> str:
    """D2 命令执行面：PowerShell 家族记 full，仅 POSIX shell 记 restricted，否则 none。"""
    for name in ("pwsh", "powershell", "powershell.exe"):
        if shutil.which(name):
            return "full"
    for name in ("bash", "sh", "zsh"):
        if shutil.which(name):
            return "restricted"
    return "none"


def probe_taskboard(cwd: str) -> tuple[str, list[str]]:
    """D3 任务板面：脚本只探文件任务板约定；官方任务板由模型侧查工具表。"""
    if os.path.isfile(os.path.join(cwd, "docs", "tasks.md")):
        return "file", []
    return "none", ["任务板（D3）只能由模型侧看自己的工具表：脚本未发现 docs/tasks.md，暂记 none"]


def probe_skillctl(home: str) -> tuple[str, list[str]]:
    """D5 技能开关层级：技能根目录可写且无只读属性 → writable。"""
    skills_root = os.path.join(home, "skills")
    if not os.path.isdir(skills_root):
        return "unknown", ["技能根目录不存在（%s）：开关层级未知" % skills_root]
    try:
        info = os.stat(skills_root)
    except OSError as error:
        return "unknown", ["技能根目录读不动（%s）：%s" % (skills_root, error)]
    if not os.access(skills_root, os.W_OK):
        return "readonly", []
    readonly_flag = getattr(os.stat, "FILE_ATTRIBUTE_READONLY", 0x1)
    if getattr(info, "st_file_attributes", 0) & readonly_flag:
        return "readonly", []
    return "writable", []


def _asar_package_json_version(asar_path: str) -> str | None:
    """从 Electron 的 `app.asar` 中读取 `<asar>/package.json` 的 `version`；读不出返回 `None`。

    asar 头部 `<4I` = (schema, pickle_len, payload_len, json_len)，头部 Pickle 已含 4 字节对齐，
    数据区文件紧密拼接，直接定位到 `8 + pickle_len + offset`（不加额外 4 字节对齐）。
    """
    try:
        with open(asar_path, "rb") as handle:
            header = handle.read(16)
            if len(header) < 16:
                return None
            _schema, pickle_len, _payload_len, json_len = struct.unpack("<4I", header)
            if json_len <= 1 or json_len > 64 * 1024 * 1024:
                return None
            tree = json.loads(handle.read(json_len).decode("utf-8"))
            node = (tree.get("files") or {}).get("package.json")
            if not isinstance(node, dict):
                return None
            offset = int(node.get("offset", -1))
            size = int(node.get("size", -1))
            if offset < 0 or size <= 0 or size > 1024 * 1024:
                return None
            handle.seek(8 + pickle_len + offset)
            payload = json.loads(handle.read(size).decode("utf-8"))
            version = payload.get("version")
            return str(version) if version else None
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return None


def probe_host_version(home: str) -> tuple[str, str]:
    """宿主版本 → `(版本, 来源)`；拿不到返回 `("unknown", "unknown")`。"""
    home_real = os.path.realpath(home)
    for base in (os.path.dirname(home_real), home_real):
        asar = os.path.join(base, "app", "resources", "app.asar")
        version = _asar_package_json_version(asar) if os.path.isfile(asar) else None
        if version:
            return version, "app-asar"
    candidates = [
        os.path.join(home, "profiles", "node_modules", "@deepseek-ai", "dsh", "package.json"),
        os.path.join(home, "profiles", "web", "node_modules", "@deepseek-ai", "dsh", "package.json"),
    ]
    for candidate in candidates:
        try:
            with open(candidate, "r", encoding="utf-8-sig") as handle:
                version = json.load(handle).get("version")
                if version:
                    return str(version), "profiles-anchor"
        except (OSError, ValueError):
            continue
    return "unknown", "unknown"


def evidence_value(raw: object) -> object:
    """把一条证据值收成三态：`True` / `False` / `"unknown"`（拿不到 ≠ 否）。"""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip() != "":
        return raw
    return EVIDENCE_UNKNOWN


def resolve_write_scope_gate(home: str, plugin: dict | None) -> tuple[str, str, list[str]]:
    """写作用域门的权威档位（三态：真档位 / `absent` / `unknown`）。"""
    if isinstance(plugin, dict) and isinstance(plugin.get("config"), dict):
        reported = plugin["config"].get(WRITE_SCOPE_GATE_KEY)
        if isinstance(reported, str) and reported in WRITE_SCOPE_GATE_MODES:
            return reported, "boundary-report", []
    relative = "/".join(PLUGIN_SCHEMA_RELATIVE)
    schema_path = os.path.join(home, *PLUGIN_SCHEMA_RELATIVE)
    if not os.path.isfile(schema_path):
        if not os.path.isdir(os.path.join(home, "plugins", PLUGIN_ID)):
            return WRITE_SCOPE_GATE_ABSENT, "absent", []
        return EVIDENCE_UNKNOWN, "unknown", [
            "插件源码 %s 读不到：写作用域门的真缺省取不出来，档位记 unknown（**不许当 off 用**）" % relative]
    try:
        with open(schema_path, "r", encoding="utf-8-sig") as handle:
            for number, line in enumerate(handle, start=1):
                matched = WRITE_SCOPE_GATE_DECL.search(line)
                if matched is None:
                    continue
                value = matched.group(1)
                origin = "plugin-default(%s:%d)" % (relative, number)
                if value in WRITE_SCOPE_GATE_MODES:
                    return value, origin, []
                return EVIDENCE_UNKNOWN, "unknown", [
                    "插件源码 %s:%d 声明的 writeScopeGate 缺省值 %r 不在 %s 里：档位记 unknown（不许按某个档位行事）"
                    % (relative, number, value, "/".join(WRITE_SCOPE_GATE_MODES))]
    except OSError as error:
        return EVIDENCE_UNKNOWN, "unknown", [
            "插件源码 %s 读不动（%s）：写作用域门档位记 unknown" % (relative, error)]
    return EVIDENCE_UNKNOWN, "unknown", [
        "插件源码 %s 里没有 writeScopeGate 的声明行：档位记 unknown（**不许当 off 用**）" % relative]


def read_plugin_boundary(home: str, now_ms: int) -> tuple[dict | None, list[str], list[str], list[str], bool]:
    """读取宿主插件写出的边界报告，返回 `(报告或 None, unknowns, degradations, 运行提示, 是否过期)`。"""
    unknowns: list[str] = []
    degradations: list[str] = []
    notes: list[str] = []
    path = os.path.join(home, BOUNDARY_RELATIVE)
    if not os.path.isfile(path):
        degradations.append(DEG_NO_ENFORCEMENT)
        unknowns.append("插件边界报告不存在（%s）：D4 事件拦截面只能由插件自报，本次按 unknown 处理" % path)
        return None, unknowns, degradations, notes, False
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            report = json.load(handle)
    except (OSError, ValueError) as error:
        degradations.append(DEG_BAD_SCHEMA)
        unknowns.append("插件边界报告读不出来（%s）：%s" % (path, error))
        return None, unknowns, degradations, notes, False
    if isinstance(report, dict):
        generated_by = report.get("generatedBy")
        if isinstance(generated_by, str) and generated_by.startswith(PROBE_GENERATOR_PREFIXES):
            # 防自吃死循环：历史误用 `--out` 写入的探针输出不是插件自报，严禁走 DEG_BAD_SCHEMA。
            degradations.append(DEG_NO_ENFORCEMENT)
            unknowns.append(MSG_PROBE_SELF_OUTPUT)
            notes.append("检测到 %s 由探针写出（generatedBy=%s）而非宿主插件自报：已忽略并按插件报告未生成处理"
                         % (path, generated_by))
            return None, unknowns, degradations, notes, False
    if not isinstance(report, dict) or report.get("schema") != SCHEMA:
        degradations.append(DEG_BAD_SCHEMA)
        unknowns.append("插件边界报告的 schema 不是 %s（实际 %r）：不做兼容解析，按 generic 处理"
                        % (SCHEMA, (report or {}).get("schema") if isinstance(report, dict) else type(report).__name__))
        return None, unknowns, degradations, notes, False
    try:
        generated_at = datetime.datetime.fromisoformat(str(report["generatedAt"]).replace("Z", "+00:00"))
        if generated_at.tzinfo is None:
            generated_at = generated_at.replace(tzinfo=datetime.timezone.utc)
        age_ms = now_ms - int(generated_at.timestamp() * 1000)
    except (KeyError, ValueError) as error:
        degradations.append(DEG_BAD_SCHEMA)
        unknowns.append("插件边界报告的 generatedAt 解析不了：%s" % error)
        return None, unknowns, degradations, notes, False
    future = age_ms < -FUTURE_TOLERANCE_MS
    stale = age_ms > MAX_AGE_MS or future
    if stale:
        if future:
            degradations.append(DEG_FUTURE)
            unknowns.append("边界报告生成于 %s：时间戳来自未来（时钟偏移？）——有效期判据失效，"
                            "按超期同档处置" % report.get("generatedAt"))
            notes.append("报告的时间戳来自未来（生成于 %s）：时钟偏移或写入方时钟不准，按超期同档处置"
                         % report.get("generatedAt"))
        else:
            degradations.append(DEG_STALE)
            notes.append("插件边界报告已超期（生成于 %s）：需由宿主插件重启或重载刷新，探针无法代写 D4 自报"
                         % report.get("generatedAt"))
    return report, unknowns, degradations, notes, stale


def lower_tier(a: str, b: str) -> str:
    """两个真等级里较低的那个。"""
    return a if TIERS.index(a) <= TIERS.index(b) else b


def resolve_effective(capability: str, enforcement: str) -> str:
    """effective = min(capability, enforcement)；两个 unknown 各按设计 §5.3 处置。"""
    if capability == "unknown":
        return "unknown"
    if enforcement == "unknown":
        return lower_tier(capability, "L3a")
    return lower_tier(capability, enforcement)


def derive_advice(effective: str, write_scope_gate: str) -> tuple[list[str], str]:
    """③④ 同源推导（与插件侧 `deriveDeploymentAdvice` 逐条同构）。"""
    lines: list[str] = []
    if effective != "L3b":
        lines.append(DEG_NO_ENFORCEMENT)
    gate_known = write_scope_gate in WRITE_SCOPE_GATE_MODES
    if write_scope_gate == "enforce":
        pass
    elif gate_known:
        lines.append("writeScopeGate=%s：写作用域仅告警，不 deny" % write_scope_gate)
    elif write_scope_gate == WRITE_SCOPE_GATE_ABSENT:
        lines.append("writeScopeGate 不存在（本机没有这道门）：写作用域只作建议，更没有 deny")
    else:
        lines.append("writeScopeGate 档位读不出来（unknown）：按只告警处置，禁止宣称有强制")
    if effective == "L3b":
        if write_scope_gate == "enforce":
            return lines, "建议动作：按 L3b 用写作用域强制门，并把越界当成拒绝。"
        if gate_known:
            return lines, ("建议动作：宿主能在工具执行前 deny，但写作用域门当前只告警（writeScopeGate=%s）："
                           "越界不会拦，别当强制用；真要拦就把门开到 enforce。" % write_scope_gate)
        return lines, ("建议动作：宿主能在工具执行前 deny，但写作用域门的档位没读到（%s）："
                       "按只告警处置，别当强制用；先跑一次探测把档位读出来。" % write_scope_gate)
    if effective == "L3a":
        return lines, "建议动作：按 L3a 行动——写作用域只作建议，先保守串行，别依赖 deny。"
    if effective in LOWER_TIER_ADVICE:
        return lines, LOWER_TIER_ADVICE[effective]
    return lines, "建议动作：先拿到一份可用的边界报告（跑一次 probe_host，或回答五问清单），再决定用哪一级流程。"


def probe_capability(host: str, shell: str, taskboard: str) -> str:
    """宿主天花板：DSH ⇒ L3b、WorkBuddy ⇒ L3b、generic 按阶梯。"""
    if host == "dsh":
        return "L3b"
    if host == "workbuddy":
        return "L3b"
    return "L2" if taskboard in ("official", "file") else ("L0" if shell == "none" else "L1")


def read_reported_capability(plugin: dict | None) -> str | None:
    """读插件报告里自报的 `capability`（仅对账，不参与定级）。"""
    if not isinstance(plugin, dict):
        return None
    levels = plugin.get("levels")
    if not isinstance(levels, dict) or "capability" not in levels:
        return None
    return str(levels["capability"])


def compose(
    home: str,
    cwd: str,
    now_ms: int,
    precomputed_host: tuple[str, list[str]] | tuple[str, list[str], list[str]] | None = None,
) -> tuple[dict, list[str]]:
    """合成报告。返回 `(报告, 运行提示)`。"""
    notes: list[str] = []
    pre_unknowns: list[str] = []
    if precomputed_host is not None:
        if len(precomputed_host) == 3:
            host, host_notes, pre_unknowns = precomputed_host  # type: ignore[misc]
        else:
            host, host_notes = precomputed_host  # type: ignore[misc]
    else:
        _resolved_home, host, host_notes, pre_unknowns = resolve_host_and_home(home, cwd)
    notes.extend(host_notes)
    shell = probe_shell()
    taskboard, taskboard_notes = probe_taskboard(cwd)
    notes.extend(taskboard_notes)
    skillctl, skillctl_notes = probe_skillctl(home)
    notes.extend(skillctl_notes)

    plugin, unknowns, degradations, plugin_notes, plugin_stale = read_plugin_boundary(home, now_ms)
    notes.extend(plugin_notes)

    if plugin is not None and plugin.get("host") in HOSTS:
        host = str(plugin["host"])
    if host == "generic" and pre_unknowns:
        for item in pre_unknowns:
            if item not in unknowns:
                unknowns.append(item)

    capability = probe_capability(host, shell, taskboard)
    if plugin is None:
        if host == "dsh":
            unknowns.append("插件边界报告缺失：按设计 §5.3 第 2 行按 L3a 行动"
                            "（能力面记 DSH 宿主天花板 L3b，强制面按 unknown）")
        elif host == "workbuddy":
            unknowns.append("宿主 workbuddy：引擎 hooks 透传（2026-10-11 实测，非官方文档承诺）——"
                            "能力面记宿主天花板 L3b；未挂拦截点（enforcement=unknown）→ 按 L3a 行动，"
                            "配具名门并实测后限范围内 L3b")
    else:
        reported_capability = read_reported_capability(plugin)
        if reported_capability is not None and reported_capability != capability:
            unknowns.append("%s（报告写 %s，本脚本按宿主推导为 %s）"
                            % (MSG_CAPABILITY_MISMATCH, reported_capability, capability))

    enforcement = "unknown"
    plugin_levels = _as_dict(plugin.get("levels")) if isinstance(plugin, dict) else {}
    plugin_evidence = _as_dict(plugin.get("evidence")) if isinstance(plugin, dict) else {}
    plugin_config = _as_dict(plugin.get("config")) if isinstance(plugin, dict) else {}
    if plugin is not None:
        if plugin_stale:
            unknowns.append("插件边界报告已超期：其中的 enforcement 不采信，按 unknown 处理")
        else:
            raw_enf = plugin_levels.get("enforcement")
            enforcement = str(raw_enf) if raw_enf is not None else "unknown"
            if enforcement not in TIERS + ["unknown"]:
                enforcement = "unknown"
        if enforcement == "L3b" and plugin_evidence.get("hook.tools/pre-execute") is not True:
            unknowns.append(DEG_CONTRADICTION + "（插件报告里 enforcement=L3b 但 hook.tools/pre-execute 不是 true）")
            degradations.append(DEG_CONTRADICTION)
            enforcement = "L3a"
    if (capability in TIERS and enforcement in TIERS
            and TIERS.index(enforcement) > TIERS.index(capability)):
        unknowns.append("%s（插件报告自报 enforcement=%s 高于宿主天花板 capability=%s，收敛为 %s）"
                        % (DEG_CONTRADICTION, enforcement, capability, capability))
        degradations.append(DEG_CONTRADICTION)
        enforcement = capability

    effective = resolve_effective(capability, enforcement)

    evidence: dict[str, object] = {}
    for name in TOOL_EVIDENCE:
        evidence["tool.%s" % name] = evidence_value(plugin_evidence.get("tool.%s" % name))
    for key, value in plugin_evidence.items():
        if isinstance(key, str) and key.startswith("tool.") and key not in evidence:
            evidence[key] = evidence_value(value)
    if not plugin_evidence:
        unknowns.append("工具存在性（P8 的五项）拿不到：没有插件自报，也没有模型侧工具表可查——"
                        "这五项一律记 unknown（**拿不到 ≠ 否**；模型侧要判自己工具表里有没有这些工具）")
    evidence["hook.tools/pre-execute"] = evidence_value(plugin_evidence.get("hook.tools/pre-execute"))
    evidence["service.agentTeams"] = evidence_value(plugin_evidence.get("service.agentTeams"))
    evidence["shell.pwsh"] = shell == "full"
    evidence["skillctl"] = skillctl
    evidence_source = "plugin-report" if plugin_evidence else "none"

    gate, gate_source, gate_unknowns = resolve_write_scope_gate(home, plugin)
    unknowns.extend(gate_unknowns)
    config = {
        "coexistence": "auto",
        WRITE_SCOPE_GATE_KEY: gate,
        "writeScopeGateSource": gate_source,
    }
    has_reported_coexistence = False
    if plugin_config:
        coexistence = plugin_config.get("coexistence")
        if isinstance(coexistence, str) and coexistence.strip() != "":
            config["coexistence"] = coexistence
            has_reported_coexistence = True

    advice_lines, _advice = derive_advice(effective, config["writeScopeGate"])
    degradations.extend(advice_lines)
    if host == "workbuddy":
        degradations.append(DEG_WORKBUDDY)
    if host == "generic":
        degradations.append(DEG_GENERIC)

    # ── 来源记账（provenance，与 .ps1 严格字典序同构） ─────────────────────
    sources: dict[str, dict] = {}

    def note_source(name: str, field: str, at: str | None, stale: bool) -> None:
        entry = sources.setdefault(name, {"at": at or "unknown", "stale": bool(stale), "fields": []})
        if field not in entry["fields"]:
            entry["fields"].append(field)

    raw_at = plugin.get("generatedAt") if isinstance(plugin, dict) else None
    report_at = str(raw_at) if raw_at else None
    if isinstance(plugin, dict):
        if plugin.get("host") in HOSTS and plugin.get("host") not in (None, ""):
            note_source("plugin-report", "host", report_at, plugin_stale)
        for key in plugin_evidence:
            if isinstance(key, str):
                note_source("plugin-report", "evidence.%s" % key, report_at, plugin_stale)
        if has_reported_coexistence:
            note_source("plugin-report", "config.coexistence", report_at, plugin_stale)

    host_version, host_version_source = probe_host_version(home)
    reported_version = plugin.get("hostVersion") if isinstance(plugin, dict) else None
    if host_version_source == "unknown" and isinstance(reported_version, str) \
            and reported_version not in ("", "unknown"):
        host_version, host_version_source = reported_version, "plugin-report"
        note_source("plugin-report", "hostVersion", report_at, plugin_stale)
        if plugin_stale:
            degradations.append(DEG_STALE_VERSION)
    if gate_source == "boundary-report":
        note_source("plugin-report", "config.%s" % WRITE_SCOPE_GATE_KEY, report_at, plugin_stale)

    report = {
        "schema": SCHEMA,
        "generatedAt": datetime.datetime.fromtimestamp(now_ms / 1000, datetime.timezone.utc)
        .isoformat(timespec="seconds").replace("+00:00", "Z"),
        "generatedBy": GENERATOR,
        "host": host,
        "hostVersion": host_version,
        "hostVersionSource": host_version_source,
        "levels": {"capability": capability, "enforcement": enforcement, "effective": effective},
        "evidence": evidence,
        "evidenceSource": evidence_source,
        "config": config,
        "unknowns": unknowns,
        "degradations": sorted(set(degradations)),
    }
    if sources:
        report["provenance"] = {
            name: {
                "at": sources[name]["at"],
                "stale": sources[name]["stale"],
                "fields": sorted(sources[name]["fields"]),
            }
            for name in sorted(sources)
        }
    report["selfCheck"] = self_check(json.loads(json.dumps(report, ensure_ascii=False)))
    return report, notes


def self_check(report: dict) -> dict:
    """报告自校验：I6（设计 §6.3）+ §5.3 第 5 行的自洽子句 + 字段完整性 + 三态纪律。"""
    problems: list[str] = []
    lines: list[str] = []
    levels = report.get("levels")
    if not isinstance(levels, dict):
        return {"ok": False, "lines": ["levels 段缺失或不是对象：报告不可用"], "problems": ["levels 段缺失或不是对象"]}
    capability = levels.get("capability")
    enforcement = levels.get("enforcement")
    effective = levels.get("effective")
    legal = TIERS + ["unknown"]
    for key, value in (("capability", capability), ("enforcement", enforcement), ("effective", effective)):
        if value not in legal:
            problems.append("levels.%s 不是合法等级（实际 %r）" % (key, value))
    if not problems:
        if capability == "unknown":
            ok = effective == "unknown"
            lines.append("能力面 unknown → effective 必须是 unknown（实际 %s）" % effective)
        elif effective == "unknown":
            ok = True
            lines.append("effective 取 unknown（保守），不越界")
        else:
            bound = lower_tier(capability, "L3a") if enforcement == "unknown" else lower_tier(capability, enforcement)
            ok = TIERS.index(effective) <= TIERS.index(bound)
            lines.append("effective %s ≤ %s（capability %s / enforcement %s）" % (effective, bound, capability, enforcement))
        if not ok:
            problems.append("违反 I6：%s" % lines[-1])
    evidence = report.get("evidence")
    if not isinstance(evidence, dict):
        problems.append("evidence 段缺失或不是对象")
    else:
        for key in FIXED_EVIDENCE:
            if key not in evidence:
                problems.append("evidence 缺必需键 %s（schema 冻结：四个固定键一个都不能少）" % key)
        if enforcement == "L3b" and evidence.get("hook.tools/pre-execute") is not True:
            problems.append("enforcement=L3b 但 evidence['hook.tools/pre-execute'] 不是 true（§5.3 第 5 行：取保守值）")
        if report.get("evidenceSource") == "none":
            for key, value in evidence.items():
                if value is not False:
                    continue
                if str(key).startswith("tool.") or key in PLUGIN_REPORTED_EVIDENCE:
                    problems.append("evidence['%s'] 写成 false，但这次没有任何插件自报（evidenceSource=none）："
                                    "拿不到要写 unknown" % key)
    config = report.get("config")
    if not isinstance(config, dict):
        problems.append("config 段缺失或不是对象")
    elif not isinstance(config.get(WRITE_SCOPE_GATE_KEY), str) or config.get(WRITE_SCOPE_GATE_KEY) == "":
        problems.append("config.%s 缺失或不是非空字符串" % WRITE_SCOPE_GATE_KEY)
    for key in ("unknowns", "degradations"):
        value = report.get(key)
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            problems.append("%s 不是字符串数组" % key)
    # hostVersionSource 在外部最小 schema 夹具中可能省略；存在时必须属于合法枚举，compose 自身恒产出该键。
    raw_version_source = report.get("hostVersionSource")
    if raw_version_source is not None and raw_version_source not in HOST_VERSION_SOURCES:
        problems.append("hostVersionSource 不是合法来源（实际 %r，合法值 %s）"
                        % (raw_version_source, "/".join(HOST_VERSION_SOURCES)))
    provenance = report.get("provenance")
    if provenance is not None:
        if not isinstance(provenance, dict):
            problems.append("provenance 存在但不是对象")
        else:
            for name, entry in provenance.items():
                if not isinstance(entry, dict) or not isinstance(entry.get("fields"), list):
                    problems.append("provenance[%r] 缺 fields 数组" % (name,))
                elif not isinstance(entry.get("at"), str):
                    problems.append("provenance[%r] 缺 at（来源时刻）" % (name,))
    lines.append("schema = %s；字段齐全 = %s" % (
        report.get("schema"),
        all(key in report for key in ("generatedAt", "generatedBy", "host", "hostVersion",
                                      "levels", "evidence", "config", "unknowns", "degradations")),
    ))
    lines.append("hostVersion = %s（来源 %s）" % (report.get("hostVersion"), raw_version_source or "unspecified"))
    lines.append("evidenceSource = %s（none 时只有插件说得出来的那几项只能是 unknown）"
                 % report.get("evidenceSource"))
    lines.append("config.writeScopeGate = %s（出处 %s）" % (
        (config or {}).get(WRITE_SCOPE_GATE_KEY), (config or {}).get("writeScopeGateSource")))
    for name in TOOL_EVIDENCE:
        lines.append("evidence.tool.%s = %s" % (name, (evidence or {}).get("tool.%s" % name)))
    return {
        "ok": bool(not problems and report.get("schema") == SCHEMA),
        "lines": lines,
        "problems": problems,
    }


def human_section(report: dict) -> str:
    """人话段（设计 §5.3 的产出物格式：固定四行）。"""
    levels = report["levels"]
    _derived, advice = derive_advice(levels["effective"], report["config"]["writeScopeGate"])
    cannot = list(report["degradations"])
    for line in _derived:
        if line not in cannot:
            cannot.append(line)
    if not cannot:
        cannot = ["（没有已知限制）"]
    return "\n".join([
        "① 当前宿主：%s（版本 %s），报告由 %s 于 %s 生成"
        % (report["host"], report["hostVersion"], report["generatedBy"], report["generatedAt"]),
        "② 能力面 %s / 强制面 %s / 有效级别 %s"
        % (levels["capability"], levels["enforcement"], levels["effective"]),
        "③ 本次部署不能做的事：%s" % "；".join(cannot),
        "④ %s" % advice,
    ])


class UsageError(Exception):
    """用法错误（统一对应退出码 1）。"""


class _ArgParser(argparse.ArgumentParser):
    """覆盖 `error()`：参数不认时抛 UsageError，交由 main 返回退出码 1。"""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(message)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _ArgParser(description="宿主探测：产出可部署的边界报告（JSON → stdout）")
    parser.add_argument("--home", default=None, help="显式指定宿主家目录（最高优先级，屏蔽会话环境变量）")
    parser.add_argument("--cwd", default=None, help="判定任务板用的工作目录（缺省当前目录）")
    parser.add_argument("--out", default=None, help="额外把报告写到这个文件（禁止覆盖插件自报 boundary.json）")
    parser.add_argument("--human", action="store_true", help="把固定四行的人话段打到 stderr")
    parser.add_argument("--json", action="store_true", help="将边界报告 JSON 输出到 stdout（缺省行为，幂等开关）")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    try:
        args = parse_args(argv)
    except UsageError as error:
        sys.stderr.write("probe_host.py: 参数不认：%s\n" % error)
        sys.stderr.write(USAGE + "\n")
        return 1
    try:
        cwd = os.path.abspath(args.cwd or os.getcwd())
        home, host, host_notes, host_unknowns = resolve_host_and_home(args.home, cwd)
    except OSError as error:
        sys.stderr.write("probe_host.py: 连家目录都解析不了，探测彻底跑不动：%s\n" % error)
        return 3
    if args.home and not os.path.isdir(home):
        sys.stderr.write("probe_host.py: --home 指向的目录不存在：%s\n" % home)
        return 1
    if args.out:
        plugin_boundary_path = os.path.join(home, BOUNDARY_RELATIVE)
        if _canonical_target_path(args.out) == _canonical_target_path(plugin_boundary_path):
            sys.stderr.write(
                "probe_host.py: 拒绝写入 %s：该路径是宿主插件自报边界落点（%s），探针覆盖会导致自吃污染\n"
                % (args.out, plugin_boundary_path)
            )
            return 1
    report, notes = compose(
        home,
        cwd,
        int(datetime.datetime.now().timestamp() * 1000),
        precomputed_host=(host, host_notes, host_unknowns),
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text + "\n")
        except OSError as error:
            sys.stderr.write("probe_host.py: 报告写不进 %s：%s\n" % (args.out, error))
            return 3
    sys.stdout.write(text + "\n")
    if args.human:
        sys.stderr.write(human_section(report) + "\n")
    for note in notes:
        sys.stderr.write("probe_host.py: %s\n" % note)
    if not report["selfCheck"]["ok"]:
        sys.stderr.write("probe_host.py: 报告没通过自校验（selfCheck.ok=false，探测脚本缺陷）：%s\n"
                         % "；".join(report["selfCheck"]["problems"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
