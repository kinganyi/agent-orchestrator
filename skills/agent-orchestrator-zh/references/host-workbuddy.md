# host-workbuddy · WorkBuddy 宿主实战适配器

> **何时单跳读本篇**：D1 判出 `host='workbuddy'`（或在 WorkBuddy 多窗口/子代理环境中协作），需确认引擎 Hooks 拦截边界、`CODEBUDDY_SESSION_ID` 身份核验规程与跨体系只读隔离红线时阅读。

---

## 一、能力定级：引擎 Hooks 可达 `L3b`，默认未挂门按 `L3a`

- **`capability = L3b`**：项目级 `.codebuddy/settings.local.json` 支持引擎 `PreToolUse` Hook 透传，实测校验脚本返回 **`exit 2`** 可硬阻断工具调用（Bash / Write 均实测生效，stderr 回传模型且免重启即时生效；客户端大版本升级后需复验）。
- **`enforcement = unknown` → 默认 `effective = L3a`**：默认工作区未预置作用域拦截脚本、亦无 `boundary.json` 自报，因此**默认部署严禁宣称具备硬拦截**；仅在配妥 `.codebuddy` 具名作用域校验 Hook 并完成一次拒绝实测后，方可在该 Hook 覆盖范围内按 `L3b` 行动。默认态防覆盖依靠 **Phase 0 共享中枢剥离 + 互不重叠 `write_scopes` + 提交前跑 `scope_check.py` + Git 历史备份**。

---

## 二、D1 精确识别（防与 DSH 共存机虚报）

在同时装有 DSH 与 WorkBuddy 的机器上，`probe_host.{py,ps1}` 靠四级规则杜绝误读 `~/.dsh`（并优先读 `USERPROFILE`/`HOME` 保持双脚本家目录解析同构）：
1. **显式 `--home` / `-Home`（第一优先）**：传入显式家目录时直接扫该目录的八项特征（命中 `≥ 3` 项判 `workbuddy`；仅 `1~2` 项判 `generic` 并在 `unknowns` 提示）。
2. **活跃会话变量短路（第二优先）**：WorkBuddy 会话注入 `CODEBUDDY_SESSION_ID`（及 `CODEBUDDY_CONFIG_DIR`），命中即锁定 `host='workbuddy'`，家目录取 `CODEBUDDY_CONFIG_DIR` 或 `~/.workbuddy`。
3. **三处扫描面八项特征（第三优先）**：无 `--home` 且无会话变量时，在 `(cwd, dirname(cwd), ~)` 依次扫描 `USER.md`、`SOUL.md`、`MEMORY.md`、`BOOTSTRAP.md`、`AGENTS.md`、`TOOLS.md`、`.learnings`、`工作空间记忆`——某处命中 `≥ 3` 项判 `workbuddy`；最高仅命中 `1~2` 项时暂记提示，若第 4 优先级仍落入 `generic` 则写入 `unknowns`。
4. **唯一有效静态家目录（第四优先兜底）**：对等校验 `~/.dsh/profiles` 与含非空特征（八项特征或 `skills`/`config.json`/`daily`/`notes`）的 `~/.workbuddy`——空壳残留目录不判 `workbuddy`；仅一方有效判该宿主，双方并存保守判 `generic`。

---

## 三、`CODEBUDDY_SESSION_ID` 五步身份防串味规程（防 `09` F-23）

多窗口共用工作空间记忆时，模型读不到 GUI 窗口标题，极易把共享记忆中前任的第一人称叙事当成自己而错署。写共享台账、看板或记忆前必走五步：
1. **机器探测查表**：运行 `python scripts/session_id_probe.py --registry <会话注册表.md>`（读取已实测的 `CODEBUDDY_SESSION_ID`，按剥除前缀后的精确全等或 `≥8` 位唯一前缀查表，命中多行自动歧义熔断）；
2. **命中登记行**：严格按注册表映射的会话名/角色位署名；
3. **未命中或无通道（退出码 `3`）**：落款强制标 **`[⚠身份未核:<ID前8位>]`** 并报请登记，**严禁借用记忆文本中出现过的历史角色名**；
4. **只改本会话行**：更新注册表与按日分片看板（见 `09` §三）时先读后写，不碰他人行；
5. **错署轻量勘误**：历史若已错署，追加一条勘误声明指明真实编码，不强改已推 Git 历史。

---

## 四、记忆指针分层与跨体系只读桥纪律

1. **v2 详情指针分离**：`MEMORY.md` 存在客户端字符注入预算限制（重要结论前置，不写死未核阈值），只留状态行、铁律与指针，长文档下沉 `notes/`，踩坑进 `.learnings/`，长期共享看板按日分片防单文件膨胀失明。
2. **子代理不直写共享记忆 & 跨体系只读**：子代理严守“四不准”，只回传紧凑回执由主控单点更新共享记忆；与外部宿主（如 DSH 经 `workbuddy-bridge` 访问 WorkBuddy 空间，或访问外部独立代码仓）协同作业时，严守**谁的体系谁写入、跨体系一律只读检索**。
