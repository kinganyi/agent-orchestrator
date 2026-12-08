<div align="center">
  <img src="./assets/logo.svg" alt="agent-orchestrator logo" width="108" height="108" />

  <h1>agent-orchestrator</h1>

  <p><strong>把多 Agent 协同编码从“靠大模型自觉”，变成可探测、可隔离、可复跑的确定性工程纪律。</strong></p>

  <p>
    <a href="./README.md">English</a> | <strong>简体中文</strong>
  </p>

  <p>
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-3B82F6.svg?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Agent_Skills_Standard-AAIF-06B6D4.svg?style=flat-square" alt="Agent Skills Standard (AAIF)" />
    <img src="https://img.shields.io/badge/Dependencies-Zero_(纯标准库)-10B981.svg?style=flat-square" alt="Zero Dependencies" />
    <img src="https://img.shields.io/badge/Cross--Host-Claude_Code_%7C_Codex_%7C_Cursor_%7C_DSH_%7C_WorkBuddy-6366F1.svg?style=flat-square" alt="Cross-Host Compatible" />
  </p>
</div>

<div align="center">
  <h3>🎬 0.1 版概念宣传片（由 MOGA 一键生成）</h3>
  <a href="https://raw.githubusercontent.com/kinganyi/agent-orchestrator/main/assets/promo-v0.1.mp4">
    <img src="./assets/promo-v0.1-poster.png" alt="agent-orchestrator 0.1 版概念宣传片 — 点击播放" width="840" />
  </a>
  <p>
    <sub>
      ▶ <strong><a href="https://raw.githubusercontent.com/kinganyi/agent-orchestrator/main/assets/promo-v0.1.mp4">点击播放 1080p 有声宣传片（40s · 5.8 MB 原创立体声配乐）</a></strong> · <a href="./assets/promo-v0.1.mp4">仓库内查看视频文件</a><br/>
      本支 40 秒三维连续光学空间宣传片（含五乐章动态排印与卡点环境配乐）使用 <a href="https://trymoga.app"><strong>MOGA (<code>trymoga.app</code>)</strong></a> 一键生成。<br/>
      特别引用鸣谢 MOGA 官方开源仓库 <a href="https://github.com/HumanHarness/MOGA"><strong>HumanHarness/MOGA</strong></a>（<em>“Human taste, turned into lint — 为 Agent 打造的动效视频创作与审美工程工具”</em>）。
    </sub>
  </p>
</div>

---

## 为什么多开 AI 写代码总是翻车？

拉起一堆并行子代理或多开几个终端窗口很容易，但真正合入代码时，团队往往死在下面这五件事上：

- **分工重叠、共享中枢互相覆盖**：两个并行子代理同时去改 `types.ts`、`router.ts` 或 `package.json`，后写盘的静默冲掉先写盘的代码。
- **把口头禁令当内核硬锁**：提示词写了“禁止改别人目录”，就以为越界会被拦住——实际上宿主根本没挂载 `PreToolUse` / `tools/pre-execute` 拦截钩子。
- **多窗口切串 Git 分支与粗暴回滚**：隔壁窗口切了分支或跑了 `git add -A`，你的提交直接落错分支；一个子代理挂了，主控一发 `git reset --hard` 把另外两个正常子代理的未提交产物全毁了。
- **子代理跑飞没人收尾、人工补假账**：后台委派超时崩溃后账本一直挂着“在忙”死锁并发槽位，甚至有 AI 手工补写一条 `"done"` 假平账掩盖现场。
- **测试假绿报喜**：子代理回执写“测试全部通过”，实则路径不匹配全程 `0 ran (SKIP)`，或重构后断言还打在旧 Mock 空壳上。

**`agent-orchestrator`** 不搞虚头巴脑的角色扮演废话，直接从工程协议与校验工具链根治上述顽疾：**四档风险路由（轻/中/重按需启动） + 先探底盘再并发（`L0`–`L3b` 能力分级） + Phase 0/1/2 共享中枢两段式剥离 + 6 个零依赖纯本地确定性检查脚本**。

---

## 极简一键安装（One-Line Install）

本仓库内置中英双轨技能包，逻辑与工具链 100% 同构，按你的日常工作语言任选（或同时安装）：
- 中文原生版：**`agent-orchestrator-zh`**
- 英文国际版：**`agent-orchestrator`**

### 方式一：通过 Vercel `skills` CLI 一键安装（支持 Claude Code / Codex / Cursor / OpenCode 等 50+ 宿主）

```bash
# 安装中文原生版（国内开发者首选）
npx skills add kinganyi/agent-orchestrator --skill agent-orchestrator-zh

# 安装英文国际版
npx skills add kinganyi/agent-orchestrator --skill agent-orchestrator

# 或进入交互式菜单自由勾选
npx skills add kinganyi/agent-orchestrator
```

### 方式二：Cursor 插件与团队市场导入

仓库根目录已配备符合官方规范的 `.cursor-plugin/plugin.json` 与 `.cursor-plugin/marketplace.json`：
- **Cursor 市场导入**：在 Cursor 设置 → Plugins / Marketplaces 中直接添加仓库地址 `https://github.com/kinganyi/agent-orchestrator`。
- **本地插件克隆**（注意：Cursor 本地插件目录会跳过指向外部的符号链接，请直接克隆或复制）：
  ```bash
  git clone https://github.com/kinganyi/agent-orchestrator.git ~/.cursor/plugins/local/agent-orchestrator
  ```

### 方式三：手动 Git 克隆 / 复制（各宿主路径速查）

```bash
git clone https://github.com/kinganyi/agent-orchestrator.git
# 将 skills/agent-orchestrator-zh（或 skills/agent-orchestrator）复制到对应目录：
```

| 宿主工具 (Host / Harness) | 全局技能目录 (Global) | 项目级技能目录 (Project) |
| :--- | :--- | :--- |
| **Claude Code** | `~/.claude/skills/` | `.claude/skills/` |
| **OpenAI Codex CLI** | `~/.codex/skills/` 或 `~/.agents/skills/` | `.agents/skills/` |
| **Cursor** | `~/.cursor/skills/` | `.cursor/skills/` |
| **WorkBuddy** | `~/.workbuddy/skills/` | `.codebuddy/skills/` |
| **DeepSeek Harness (DSH)** | `~/.dsh/skills/` | `.dsh/skills/` |

---

## 核心架构可视化

### 1. 四档风险路由（绝不为简单活交重型流程税）

```mermaid
flowchart TD
    Req["收到开发/调研任务"] --> T0{"<= 2 个紧耦合文件<br/>或写不出明确验收命令？"}
    T0 -->|是| Solo["单人档 (Solo · 0 子代理)<br/>直接退出编排单人完成 · 零额外 Token 开销"]
    T0 -->|否| T1{"全程零磁盘写入？<br/>(多路检索 / 代码审计 / 独立盲审)"}
    T1 -->|是| Light["轻档 · 只读扇出 (Read-Only Fan-Out)<br/>免跑探针 · 同回合并发派发 subagent · 立即结束回合等通知(禁 sleep 轮询)"]
    T1 -->|否| T2{"同一时刻仅 1 名写者？<br/>(PRD -> 架构 -> 开发 -> QA 串行接力)"}
    T2 -->|是| Med["中档 · 串行接力 (Sequential Relay)<br/>强制传递上游产物全文(禁摘要丢约束) · 零先入为主独立盲审"]
    T2 -->|否| Heavy["重档 · 多写者并发 / 多窗口同仓 (Concurrent Multi-Writer)<br/>1. 跑 probe_host 核实 L0-L3b 真实有效保护级别<br/>2. Phase 0/1/2 共享中枢两段式剥离<br/>3. 物理正交 write_scopes 或预建独立 Git Worktree<br/>4. 提交前跑 scope_check 与 ledger_check 闭环"]
```

### 2. Phase 0 / 1 / 2 共享中枢文件两段式剥离法

严禁把 `index.ts`、`types.ts`、`router.ts`、`package.json` 等公共枢纽文件同时划给并行子代理：

```text
  [Phase 0 · 主控单点冻桩]
  主控亲自写好共享类型定义、接口签名空桩与公共依赖并落盘冻结。
                 │
                 ▼
  [Phase 1 · 子代理正交隔离并发]
  ┌──────────────────────────────────────┐   ┌──────────────────────────────────────┐
  │ 子代理 A                             │   │ 子代理 B                             │
  │ write_scopes: ["src/billing/**"]     │   │ write_scopes: ["src/audit/**"]       │
  │ 共享中枢文件：只读参照，严禁触碰！   │   │ 共享中枢文件：只读参照，严禁触碰！   │
  │ 回传 <=15 行防压缩紧凑回执 + 退出码  │   │ 回传 <=15 行防压缩紧凑回执 + 退出码  │
  └──────────────────┬───────────────────┘   └──────────────────┬───────────────────┘
                     └───────────────────┬──────────────────────┘
                                         ▼
  [Phase 2 · 主控单点接线与全量集成]
  主控收齐回执后统一修改共享中枢完成注册接线，跑 scope_check.py 验净，亲自复跑全量集成测试。
```

---

## 开箱即用提示词示例（Quick Start Prompts）

### 口令一：多窗口 / 团队空间主控初始化

> 加载 `agent-orchestrator-zh` 技能。先运行 `probe_host.py --human` 探测当前宿主环境，用 3 行告诉我当前的 `capability / enforcement / effective` 保护级别与边界限制。接下来我们要在这个仓库多窗口并行开发，请按规范建立带正交 `write_scopes` 的任务分工表，写共享文档前用 `session_id_probe.py` 核验会话身份，并严格执行 Git 防串分支四护栏。

### 口令二：日常单次并发派活（Phase 0/1/2 + 独立盲审）

> 按 `agent-orchestrator-zh` 编排规范，并行开发「账单导出（`src/billing`）」与「审计回调（`src/audit`）」两个模块：
> 1. 你先执行 **Phase 0**，在 `src/types.ts` 中冻结两个模块的共享接口签名桩；
> 2. **Phase 1** 并发派发两个子代理，用自包含派活卡锁死各自 `write_scopes`，要求按 `<=15` 行紧凑回执返回实跑退出码；
> 3. **Phase 2** 由你统一在 `src/router.ts` 接线、运行 `scope_check.py` 核验无越界，最后派一个只喂“产物路径 + 验收标准”（不喂实现思路）的盲审子代理做独立验收。

---

## 内置零依赖工具链速查（6 个确定性检查脚本）

双轨目录 `skills/agent-orchestrator-zh/scripts/` 与 `skills/agent-orchestrator/scripts/` 下均内置同一套完整脚本：

> **纯本地零依赖安全承诺（Zero-Trust & Zero-Dependency Guarantee）**：
> - **100% 纯标准库**（Python 3.8+ / Windows PowerShell 5.1+）—— 零第三方 `pip` / `npm` 依赖，装完即跑。
> - **100% 零网络请求** —— 无遥测、无外连下载、纯本地离线只读校验。
> - **高安全基线** —— 零 `shell=True`、零 `eval`/`exec`，且核心校验器均内置 `--selftest` 变异阴性自检套件（先证坏输入必红、再证好输入必绿）。

| 脚本名称 | 核心职责与解决的工程痛点 | 调用示例与退出码契约 |
| :--- | :--- | :--- |
| **`probe_host.py`** | 五维宿主探测（`D1`–`D5`）：四级活跃会话变量优先级链（根治多宿主共存误判）、直读 Electron `app.asar` 版本、合并 `collab-ops/boundary@1` 裁定 `L0`–`L3b`。 | `python -B scripts/probe_host.py --human`<br/>退出码 `0` 完成 · `1` 参数/保护路径拒绝 · `3` 不可读 |
| **`probe_host.ps1`** | 无 Python 的 Windows 环境原生同构探针（UTF-8 with BOM），输出 JSON 与人话摘要同 `.py` 逐字对齐。 | `powershell -NoProfile -File scripts/probe_host.ps1 -Human`<br/>退出码 `0` / `1` / `3` |
| **`scope_check.py`** | 写作用域越界与冲突检查器：按路径分量判定覆盖、检出 4 类违规（`unresolvable` / `out-of-workspace` / `out-of-scope` / `overlap`）、按 `runId` 精确核销账本已结算任务、支持 Windows Junction `realpath` 别名挽回。 | `python -B scripts/scope_check.py --owner dev-a --scope src/billing --target src/billing/api.ts`<br/>`python -B scripts/scope_check.py --selftest` |
| **`ledger_check.py`** | 协作账本（`ledger.jsonl` v2 / v1）健康体检：揪出超 30m 心跳 TTL 的僵尸委派、重复/孤儿结算行，并严厉拦截 `manual-settlement` 人工假平账；空账本诚实报 `checked: false` 拒绝假绿。 | `python -B scripts/ledger_check.py --ttl-minutes 30`<br/>`python -B scripts/ledger_check.py --selftest` |
| **`session_id_probe.py`** | 多窗口会话身份核验器：探测 `CODEBUDDY_SESSION_ID` / `DSH_SESSION_ID` / `CLAUDE_SESSION_ID` 等通道，与会话注册表做剥前缀严格开头匹配，多行冲突自动触发 `ambiguous` 歧义熔断。 | `python -B scripts/session_id_probe.py --registry docs/sessions.md --human`<br/>`python -B scripts/session_id_probe.py --selftest` |
| **`doc_lifecycle_check.py`** | 文档增殖治理检查器：强制区分**状态投影（活文档）**与**历史事件（`archive/YYYY-MM/`）**，校验根级投影 `<=15` 篇、禁 `-v2`/`-final`/`-复核2`/`-YYYYMMDD` 后缀、核验 `as-of` ISO 时区时间戳。 | `python -B scripts/doc_lifecycle_check.py --docs ./docs`<br/>`python -B scripts/doc_lifecycle_check.py --selftest` |

---

## 仓库目录结构

```text
agent-orchestrator/
├── .cursor-plugin/
│   ├── plugin.json               # Cursor 插件标准清单
│   └── marketplace.json          # Cursor Marketplace 索引清单 (Developer Tools / Productivity)
├── assets/
│   ├── logo.svg                  # 512x512 现代几何编排矢量图标
│   ├── promo-v0.1-poster.png     # 1080p 光学高清预览海报 (<360 KB)
│   └── promo-v0.1.mp4            # 0.1 版 40s 1080p 有声概念宣传片 (由 MOGA 生成)
├── skills/
│   ├── agent-orchestrator/       # 英文国际主版 (name: agent-orchestrator)
│   │   ├── SKILL.md              # L1 零跳热路径 (<100 行)
│   │   ├── references/           # 10 篇单跳深层契约与宿主适配器
│   │   └── scripts/              # 6 个零依赖确定性检查脚本
│   └── agent-orchestrator-zh/    # 中文原生版 (name: agent-orchestrator-zh)
│       ├── SKILL.md              # L1 零跳热路径 (<100 行)
│       ├── references/           # 10 篇单跳深层契约与跨宿主实战适配器
│       └── scripts/              # 6 个零依赖确定性检查脚本
├── .gitattributes                # 跨平台强制 LF 行尾契约
├── .gitignore
├── LICENSE                       # MIT 开源许可证
├── README.md                     # 英文国际主页
└── README.zh-CN.md               # 简体中文主页
```

---

## 开源许可（License）

本项目基于 [MIT License](./LICENSE) 开源。Copyright (c) 2026 [kinganyi](https://github.com/kinganyi)。
