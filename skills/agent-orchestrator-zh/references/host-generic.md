# host-generic · 现代通用宿主实战适配器（Claude Code / Codex CLI / L2–L0）

> **何时单跳读本篇**：`probe_host` 输出 `host='generic'`（涵盖 Claude Code、Codex CLI 及其他各类 IDE Agent / CLI / 纯对话宿主），或报告损坏需走 `L2 / L1 / L0` 通用安全降级闭环时阅读。

---

## 一、Claude Code 适配（`Task` 并发 + `PreToolUse` 晋升局部 `L3b`）

Claude Code 在 `collab-ops/boundary@1` 三元枚举中归为 `host='generic'`（D1 通过活跃会话变量 `CLAUDECODE` / `CLAUDE_CODE_ENTRYPOINT` 识别，禁止回落误读本机 `~/.dsh`）：
- **定级与并发调度**：默认具备原生 `Task` 子代理与 Shell，定级 **`L2`**。只读扇出（检索/审计/零先入为主盲审）同回合并行发出多个 `Task` 即可，免前置探测；多写者并行须先由主控完成 Phase 0 共享中枢接口桩冻结（`SKILL.md` §3），重改动预建 `git worktree add ../wt-<模块> -b feat/<模块>` 并在各 `Task` prompt 中写死各自 Worktree **绝对路径**。
- **`PreToolUse` 硬拦截门开启局部 `L3b`**：在项目 `.claude/settings.local.json` 的 `hooks.PreToolUse` 中对 `matcher: "Write|Edit|MultiEdit"` 挂载作用域校验脚本，解析 `stdin` JSON 的 `file_path` 并调用 `scripts/scope_check.py`——合法放行返 `exit 0`；检出越界或重叠时向 `stderr` 打印违规原因并返回 **`exit 2`**（Claude Code 内核收到 `2` 会当场阻断写入并将 `stderr` 回传模型自纠）。注意：钩子不覆盖 `Bash`，任务卡仍须严禁 Shell 重定向写盘旁路。

---

## 二、Codex CLI 适配（OS 沙箱边界 + Worktree 物理分片）

Codex CLI 在探测报告中同样归为 `host='generic'`：
- **D1 会话变量防劫持铁律**：Windows 开发机常在用户级环境变量永久配置 `CODEX_HOME`（安装目录），因此识别“当前正运行在 Codex CLI 会话内”**只能依据会话期变量 `CODEX_SANDBOX` 或 `CODEX_THREAD_ID`**，严禁用常驻 `CODEX_HOME`。
- **利用 OS 沙箱档位做物理读写隔离**：
  1. **只读调研与独立盲审实例**：以 `read-only` 沙箱档位启动，由操作系统底层直接封死一切写盘可能，提供零越界风险的只读审查环境。
  2. **多写者 Worktree 物理分片**：单会话无内生子代理工具时定级 `L1`；当由上层编排脚本或多终端并行启动多个 `workspace-write` 实例时，**必须为每个实例分配独立预建的 Git Worktree 目录作为其启动工作目录（`cwd`）**——使每个实例的 OS 写沙箱天然锁死在各自 Worktree 目录树内，物理上无法涂改兄弟实例文件；主干合并前统一跑 `python scripts/scope_check.py` 与 `git diff --stat` 验净。

---

## 三、通用 `L2 / L1 / L0` 三级安全降级闭环

| 实际级别 | 判定特征 | 标准协作闭环规程 | 严禁越线的假承诺 |
|---|---|---|---|
| **通用 `L2`** | 工具表有原生子代理/任务板，无硬拦截钩子 | 发自包含派活卡（`SKILL.md` §4）+ Phase 0/1/2 剥离共享文件 + 提交前跑 `scope_check.py` | 禁把“任务板已登记”说成“文件互斥锁” |
| **通用 `L1`** | 有 Shell 命令执行，无子代理/原生任务板 | 原地维护 `docs/tasks.md`（模板见 `09` §三）：开工认领行填 `write_scopes`、跨日按日目录分片、提交前同链双核分支并跑 `scope_check.py` | 禁把“有自检脚本”说成“实时防覆盖”（真兜底是 Git 历史与精确暂存） |
| **通用 `L0`** | 纯对话：无 Shell、无写盘工具、无子代理 | **首句明示本环境不支持多 Agent 并行**；拆单线有序清单逐项推进，阶段节点输出 `SESSION_STATE` 五段断点快照（`09` §三） | **严禁声称“已开启多 Agent 并行 / 已自动跑脚本自检”** |

- **探测脚本跑不动时的唯一退路**：当 Shell 受限导致 `probe_host` 返回退出码 `3` 或无法执行时，严格按 `02-宿主探测协议.md` §四 的**手工问询五问**逐项向用户确认，未确认项一律取保守值并在 `unknowns` 显式列出，绝不靠猜测虚报保护级别。
