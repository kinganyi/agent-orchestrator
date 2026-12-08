# 01 · Capability Levels & Host Matrix

> **When to read this reference (single-hop)**: Load this document when interpreting the three `levels` fields from `probe_host`, ruling on an effective operational tier when a boundary report is missing or contradictory, or comparing concurrency enforcement ceilings across agent hosts. This file is the **single authoritative source for `L0–L3b` definitions, the three-field `levels` model, and the 9-row ruling table**.

---

## 1. Authoritative `L0–L3b` Five-Tier Taxonomy

Agent hosts differ fundamentally in what they can physically enforce during concurrent multi-agent execution. The tier enum is strictly monotonic: `['L0', 'L1', 'L2', 'L3a', 'L3b']` (aligned with `BOUNDARY_TIERS` in `dsh-hive/src/contracts.ts`).

| Tier | Name | Physical Criterion | Capabilities Unlocked | Inherent Boundary |
|---|---|---|---|---|
| **L0** | Prompt-Only | No shell access, no native taskboard; pure chat | Single-threaded step-by-step checklist | **Never promise multi-agent concurrency**; cannot run verification scripts or isolate writes |
| **L1** | File-Protocol | Shell available; `docs/tasks.md` acts as shared coordination state | Durable task tracking, local check scripts (`scope_check.py`), Git audit trail | Markdown taskboards are passive records—they cannot stop concurrent overwrites |
| **L2** | Native Subagent / Taskboard | Toolset exposes native subagents (`subagent`/`Task`) or shared taskboards (`team_task_*`) | Isolated context delegation, advisory write-scope overlap warnings | Native `write_scopes` are **advisory only**; overlapping writes are warned, never blocked |
| **L3a** | Extension / Advisory Surface | Coordination plugin active (e.g., `de_ws_*` soft locks, `ledger.jsonl` service) | Cross-session soft-lock broadcasts, automatic run open/settle & heartbeat TTL reaping | Visibility is not enforcement: registered tools alone do not reject out-of-scope writes |
| **L3b** | Kernel Pre-Execute Gate | Pre-execution hook (`tools/pre-execute` or `PreToolUse` returning exit `2`) is wired and set to `enforce` | **Hard synchronous rejection** on out-of-scope, unrecorded-scope (`[]`), or overlapping writes | Only intercepts gated write tools (`write`/`edit`); cannot block shell redirections (`>` / scripts) |

---

## 2. Orthogonal `levels` Triad & Read-Side Hard Rules

| Field | Authoritative Semantics | Source of Truth | Domain |
|---|---|---|---|
| `capability` | **Architectural Ceiling**: maximum tier the host architecture can support (independent of current toggles) | D1 host identity + §3 Host Matrix | `L0`–`L3b` / `unknown` |
| `enforcement` | **Live Deployment Reality**: enforcement tier currently wired and active in this running instance | Self-reported by the hook-owning plugin (`boundary.json`); unobservable externally | `L0`–`L3b` / `unknown` (missing, stale, or contradictory -> `unknown`) |
| `effective` | **Operational Action Tier**: the tier your orchestration plan must actually obey | `min(capability, enforcement)`; **capped at `L3a` whenever `enforcement=unknown`** | `L0`–`L3b` / `unknown` |

**Four Read-Side Hard Rules**:
1. **Conservative `unknown` Cap**: Whenever `enforcement=unknown`, `effective` is capped at `L3a` (`min(capability, 'L3a')`). You must orchestrate assuming **zero kernel write rejection**, relying on Phase 0/1/2 directory partitioning.
2. **Downward Clamp on Over-Claim**: If a report claims `enforcement > capability`, clamp `effective` down to `capability` and record the contradiction in `unknowns`.
3. **Downgrade on Missing Hook Evidence**: If a report claims `enforcement=L3b` while `evidence['hook.tools/pre-execute'] !== true`, downgrade `effective` to `L3a` and flag the contradiction in `unknowns`.
4. **Freshness TTL & Clock-Skew Constants**: Boundary reports expire after **7 days** (`604,800,000 ms`); future timestamp skew tolerance is **5 minutes** (`300,000 ms`—timestamps further in the future are rejected just like stale reports).

---

## 3. Cross-Host Capability Matrix

> In `collab-ops/boundary@1`, `host` strictly obeys the ternary enum `{'dsh', 'workbuddy', 'generic'}`. Claude Code and Codex CLI emit `host='generic'` and derive their operational tier from active tools, hooks, and OS sandboxes.

| Host Environment | `host` Enum | `capability` | Default `effective` Reality | Key Concurrency Mechanisms | Host Adapter |
|---|---|---|---|---|---|
| **DSH** | `'dsh'` | **`L3b`** | **`L3a`** without fresh plugin report or when gate is `warn`; **`L3b`** when hook is wired + `enforce` | `subagent`/`workflow` + `tools/pre-execute` waterfall + `dsh-hive` | `references/host-dsh.md` |
| **WorkBuddy** | `'workbuddy'` | **`L3b`** | **`L3a`** by default (no gate wired); local **`L3b`** after wiring & verifying `.codebuddy` `PreToolUse` | Subagents + `CODEBUDDY_SESSION_ID` + `PreToolUse` (`exit 2`) | `references/host-workbuddy.md` |
| **Claude Code** | `'generic'` | **`L2`** (local **`L3b`** w/ hook) | **`L2`** by default; local **`L3b`** when `.claude` `PreToolUse` (`exit 2`) calls `scope_check.py` | `Task` subagents + Git Worktree + `PreToolUse` hook | `references/host-generic.md` §1 |
| **Codex CLI** | `'generic'` | **`L1` / `L2`** | **`L1`** single session; **`L2`** when paired with external runner or file taskboard | OS `read-only` / `workspace-write` sandbox + Worktree sharding | `references/host-generic.md` §2 |
| **Generic Agent** | `'generic'` | **`L2` / `L1` / `L0`** | Falls into `L2` (subagents) -> `L1` (shell) -> `L0` (chat-only) | `docs/tasks.md` (`L1`) or sequential checklist (`L0`) | `references/host-generic.md` §3 |

---

## 4. Authoritative 9-Row Ruling Table

| # | Live Deployment Scenario | `capability` | `enforcement` | `effective` & Required Orchestration Posture |
|---|---|---|---|---|
| 1 | DSH · `hook.tools/pre-execute=true` · gate `enforce` | `L3b` | `L3b` | **`L3b`**: Kernel write-scope gate active (still forbid shell-redirection bypass in handoff cards) |
| 2 | DSH · `hook.tools/pre-execute=true` · gate `off` or `warn` | `L3b` | `L3b` | Tier reads `L3b`, but **gate only warns without rejecting** -> enforce physical directory isolation as **`L3a`** |
| 3 | DSH · Plugin loaded, pre-execute hook unwired | `L3b` | `L3a` | **`L3a`**: Advisory soft locks & ledger active; no kernel write rejection |
| 4 | DSH · Claims `L3b` enforcement while hook evidence is `false` | `L3b` | `L3a` | **`L3a`**: Conservative downgrade; surface contradiction in `unknowns` |
| 5 | DSH · `boundary.json` missing, stale (>7d), bad schema, or >5m future skew | `L3b` | `unknown` | **`L3a`**: `unknown` caps at `L3a`; explicitly state hard write blocking is unverified |
| 6 | WorkBuddy · Default workspace without verified `.codebuddy` hook | `L3b` | `unknown` | **`L3a`**: Partition directories + run `scripts/scope_check.py`; local `L3b` only after live `exit 2` test |
| 7 | Generic (incl. default Claude Code) · Native subagents or taskboard present | `L2` | `unknown` | **`L2`**: Self-contained handoff cards + Phase 0 shared-hub stubbing |
| 8 | Generic (incl. single Codex CLI) · Shell available, no native taskboard | `L1` | `unknown` | **`L1`**: Track scopes in `docs/tasks.md` + pre-commit `scripts/scope_check.py` |
| 9 | Generic · Pure chat without shell or subagents | `L0` | `unknown` | **`L0`**: Solo sequential checklist; never promise parallel multi-agent execution |
