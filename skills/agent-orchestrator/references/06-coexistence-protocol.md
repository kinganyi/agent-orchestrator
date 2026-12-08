# 06 · Native Host Coexistence & Command Yield Protocol

> **When to read this reference (single-hop)**: Load this document when a host's native multi-agent subsystem (e.g., DSH official Agent Teams `team_task_*`) runs alongside an orchestration extension (e.g., `dsh-hive`), and you need to rule on task state ownership, command yield, UI slot non-interference, or single-provider tool registration. Protocol identifier: `CoexistenceProtocol v1` (P1–P8).

---

## 1. Two Architectural Premises: Orthogonal UI Slots & Advisory Native Taskboards

1. **Header vs. Body Slot Orthogonality**: Official `client-ui-agent-team` mounts into the conversation **header** slot (`conversation.session.header.actions`, `id: 'agent-team'`), whereas `dsh-hive` mounts its operations panel into the **body / sidebar** surface. There is zero DOM or slot-ID collision; the real engineering problem is **single source of truth and single point of command**.
2. **Official `write_scopes` Are Still Advisory**: Official native taskboards emit overlap warning strings (`writeScopeWarnings`) and **never block file mutations**. Consequently, even after yielding taskboard command to the official subsystem, kernel write-scope gates, advisory soft locks (`de_ws_*`), and Phase 0 shared-hub decoupling remain mandatory.

---

## 2. P1–P8 Coexistence & Command Yield Clauses

| Clause | Core Mechanism | Verifiable Invariant & Boundary |
|---|---|---|
| **P1 · Zero Shadowing** | Extensions never register slot ID `'agent-team'`, never strip official bundle entries from host profiles, and never block official coordination tools inside pre-execute hooks | Header `'agent-team'` action stays intact; `0` occurrences of `'agent-team'` registration in extension source |
| **P2 · Single Source of Truth** | Team-domain facts (agent tree, task cards, inbox messages, completion states) belong solely to **host-native event projections**; extension ledgers store only `runId`, terminal `cause`, heartbeats, and TTL reaping | Extension write paths never mutate native Team state; read paths consume native projections directly |
| **P3 · Command Yield** | When any official command signal fires ((1) session belongs to an official `agentTeams` tree, or (2) official `team_task_*` tools are active), extension task views switch to **read-only mirror mode**, retaining only three additive layers: **terminal/TTL reaping, capability boundary reporting, and cross-session review** | On any state discrepancy, **official state wins unconditionally**; extension logs a `divergence` badge and never writes back |
| **P4 · Configurable Arbitration** | `coexistence` config enum: `auto` (**default**, yields automatically under P3), `mirror-official` (always read-only mirror), `ours-first` (extension taskboard leads **only when official Agent Teams is absent**) | `ours-first` means *"lead when official is disabled"*, never *"override active official tools"* |
| **P5 · Observable Rulings** | Every command yield or state divergence appends a timestamped record (with matched signal and clause ID) to `<agent-home>/logs/collab-ops/coexistence.jsonl` | Diagnostic panel and JSONL audit log explain exactly why a view is currently in read-only mirror mode |
| **P6 · Third-Party Panel Harmony** | If a third-party layout manager hides an extension view, surface a clean banner with restore steps—**never fight layout managers via brittle DOM injection** | Survives host DOM upgrades cleanly; operators see exact recovery steps in diagnostics |
| **P7 · Zero Duplicate Rendering** | Official UI renders roster and task badges in the header; extensions register **zero bytes** in the header slot and reuse consistent empty-state copy when idle | Header slot registrations in extension client code equal `0` |
| **P8 · Unique Tool Ownership** | Same-named tool families (`memory`, `dtodo`, `skill_manage`) must have **at most one active provider** at any time (host `tools.register` overwrites last-writer-wins, leaving competing background file locks if two plugins coexist) | Switch providers offline atomically (retire legacy plugin before enabling replacement); verify active owner via `evidence.tool.*` in `boundary.json` |

---

## 3. Pre-Flight Command Yield Decision Tree

```text
Are native host coordination tools (e.g., team_task_* / list_agents) active in this session?
├─ No  -> P4 `ours-first` applies: orchestrate via `dsh-hive` role tools or L1 file taskboard (`docs/tasks.md`), preserving P1 & P8
└─ Yes
    ├─ Signal 1: Current session is inside an official agentTeams tree (e.g., Timeline / parent delegation active) ──┐
    ├─ Signal 2: Official team_task_* / send_message tools are callable in the live toolset                        ──┴─ Either fires:
    │    └─ Trigger P3 Command Yield:
    │         · Create, claim (CAS expected_revision), wire dependencies, and complete tasks exclusively via official `team_task_*`;
    │         · Extension taskboard switches to read-only mirror (official wins on conflict; log `divergence` only);
    │         · Extension provides 3 orthogonal layers: terminal/30m heartbeat reaping (`ledger.jsonl`), capability probing & write-scope gate/soft-locks, and cross-session broadcasts
    └─ Offline / Indeterminate -> Default to `auto` read-only mirror and record "official command state unverified" in `unknowns`
```
