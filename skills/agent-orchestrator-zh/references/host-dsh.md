# host-dsh · DSH 宿主实战适配器

> **何时单跳读本篇**：在 DeepSeek Harness（DSH，`host='dsh'`）中编排协作，需查核 DSH 原生工具族与 `dsh-hive` 协同工具族分工、Worktree 并发目录契约、会话身份双通道、或本机 Junction 目录拓扑注意事项时阅读。

---

## 一、能力定级与 `boundary.json` 现测口径

- **`capability = L3b`**：DSH 内核具备可重排的 `tools/pre-execute` waterfall，支持返回 `{ kind: 'deny', reason }` 硬阻断工具调用。
- **`enforcement` & `effective`**：仅当 `dsh-hive` 挂上该钩子且配置 `writeScopeGate === 'enforce'` 时有效级别达 `L3b`；若盘上无鲜活插件自报 `$DSH_HOME/logs/collab-ops/boundary.json`（或系探针自写旧空壳被 `probe_host` 按 `generatedBy` 忽略），`enforcement=unknown`，**`effective` 自动封顶 `L3a`**（写作用域按建议/告警执行）。

---

## 二、DSH 原生工具族 vs `dsh-hive` 插件工具族分工表

两套工具按 `06-官方共存与让位协议.md`（P1–P8）协同，按当前会话可见工具表选用：

| 协作场景 | 首选工具 | 实战契约与调度纪律 |
|---|---|---|
| **独立模块 / 扇出调研 / 盲审** | 原生 `subagent` | **零历史继承省 Token 首选**；prompt 须自包含接口契约与 `write_scopes`；同回合批量发出后无本地独立工作**立即结束当前回合等通知，严禁 `sleep` 轮询** |
| **复杂推演紧接续写** | 原生 `subagent_fork` | 全量继承已完成回合历史；长会话慎用防上下文倍增 |
| **大规模同构扇出批处理** | 原生 `workflow` | **仅用户显式要求 workflow / 大规模编排时调用**；JS 脚本 `agent`/`pipeline`/`parallel` + `opts.schema` 校验 |
| **无状态多轮冷迭代** | 原生 `ralph` | **仅用户显式要求 Ralph 循环 / 新鲜代理迭代时调用**；每轮全新子代理，靠磁盘与长期记忆传状态 |
| **研发团队 SOP 角色接力** | `dsh-hive` `team_*` (8 角色) | 团长按 SOP 调度产品/架构/工程/QA/评审/安全/发布/复盘，自动开结 `ledger.jsonl` |
| **共享任务板与计划树** | 原生 `team_task_*` + Timeline | 官方单一真相源（CAS `expected_revision`）；`write_scopes` 仅 advisory 告警；透传 `Timeline: tree=<id>; tasks=<ids>` |
| **多窗口写前软锁协调** | `dsh-hive` `de_ws_*` | 开工 `de_ws_status()` → 写前 `de_ws_declare`（30s TTL，写盘自动续期）→ 收工 `de_ws_release({ all: true })` |
| **跨独立会话编排与通信** | `dsh-hive` `de_session` + `de_broadcast` | `spawn` 新开标准会话（支持 `agentPreset`，传 `model` 自动解析 `provider`）；**`wake` 仅代表入队，必等几秒调 `status` 确认 `running`**；通信前用 `de_broadcast(action="presence")` 核对方在线态 |
| **收尾记忆与待办落盘** | `dsh-hive` `memory` + `dtodo` | 子代理禁直接写记忆；主控收尾用 `memory(action="add", entries=[...])` 一次写 `daily` + `project` |

- **Worktree 并发目录铁律**：原生 `enter_worktree` **仅切换父会话自身目录**，且 `subagent` **无 `cwd` 参数**！多写者 Worktree 并发须由主控用 `git worktree add <绝对路径> -b <分支>` 预建独立目录，在派活卡写死子代理专属 Worktree **绝对路径**（读写用该绝对路径，`pwsh` 传 `workdir`）。

---

## 三、会话身份双通道与本机拓扑注意事项

1. **会话身份实测双通道（防 `09` F-23）**：① 运行时直接调 `de_session({ action: "me" })` 取精确 `sessionId`、别名、`cwd` 与分支；② 子进程环境已实测注入 `DSH_SESSION_ID`，跑 `python scripts/session_id_probe.py [--registry <注册表.md>]` 返退出码 `0` 并输出 `SESSION_CHANNEL=DSH_SESSION_ID`。
2. **Windows Junction 拓扑与编码护栏**：本机 `~/.dsh` 及其下 `skills` / `plugins` / `memories` 常为指向统一数据盘（如 `/data/dsh-home/` 或 `D:\dsh-home\`）的 Junction，同一战役任务卡应统一使用单一路径形态（严禁引用任何已删除的旧历史目录）；Windows PowerShell 5.1 环境禁无编码 `Get-Content` 计行数与裸 `>` 重定向，编辑 `.ps1` 后必核首三字节 `EF BB BF`；派生外部独立 Electron GUI 应用前须删除继承的 `ELECTRON_RUN_AS_NODE` 环境变量。

---

## 四、插件运行态五步现测指针（维护者自查，禁凭印象猜未接）

1. 查活进程边界与快照：`GET http://127.0.0.1:<port>/collab-ops/api/boundary` 与 `/collab-ops/api/snapshot`；
2. 跑插件装配与对账探针：在 `$DSH_HOME/plugins/dsh-hive` 执行 `node tests/apply-probe.mjs`（看末行 `FAIL 0` 与 `P11` `familyUnwired`）；
3. 查运行期生效配置：`GET /collab-ops/api/config` 核 `writeScopeGate` 与 `teamMaxConcurrent`；
4. 核磁盘协作日志：查 `$DSH_HOME/logs/collab-ops/` 下 `ledger.jsonl` 与 `coexistence.jsonl` 最新写入时间；
5. 核技能目录扫描兼容性：`node tests/skills.test.ts`。
