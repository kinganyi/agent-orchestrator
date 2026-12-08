# host-dsh · DeepSeek Harness (DSH) Host Adapter

> **When to read this reference (single-hop)**: Load this document when orchestrating inside DeepSeek Harness (`host='dsh'`) to look up the division of labor between DSH native primitives and `dsh-hive` coordination tools, the pre-created Git Worktree directory rule, dual-channel session identity verification, or Windows NTFS junction & encoding guards.

---

## 1. Capability Ruling & Live `boundary.json` Semantics

- **`capability = L3b`**: The DSH runtime kernel exposes an ordered `tools/pre-execute` waterfall capable of synchronously returning `{ kind: 'deny', reason }` before a tool mutates disk.
- **`enforcement` & `effective`**: Effective enforcement reaches `L3b` **only** when a coordination plugin (`dsh-hive`) wires `tools/pre-execute` **and** live config sets `writeScopeGate === 'enforce'`. When `<agent-home>/logs/collab-ops/boundary.json` is absent, stale, or ignored as a probe-written shell (`generatedBy` matching probe prefix), `enforcement` reads `'unknown'` and **`effective` automatically caps at `L3a`** (write scopes operate as advisory warnings).

---

## 2. DSH Native Primitives vs. `dsh-hive` Extension Suite

Both toolsets interoperate under `references/06-coexistence-protocol.md` (P1–P8). Select primitives based on the active session's tool catalog:

| Orchestration Scenario | Preferred Primitive | Operational Contract & Scheduling Discipline |
|---|---|---|
| **Isolated Module / Fan-Out Research / Blind Review** | Native `subagent` | **Zero-history token-lean default**; prompt must inline full frozen contracts & `write_scopes`. After batch-spawning in one turn with no remaining local work, **end turn immediately—never `sleep`-poll** |
| **Tight Context Continuation** | Native `subagent_fork` | Inherits all completed turns; avoid in deep sessions to prevent context multiplication |
| **Large-Scale Homogeneous Fan-Out** | Native `workflow` | **Invoke only when the user explicitly requests a workflow or large-scale orchestration**; JS `agent` / `pipeline` / `parallel` with `opts.schema` validation |
| **Stateless Multi-Round Fresh Iteration** | Native `ralph` | **Invoke only when the user explicitly requests a Ralph loop or fresh-agent iteration**; fresh child each round using workspace files as durable state |
| **Specialist Engineering Team SOP** | `dsh-hive` `team_*` (8 roles) | Lead dispatches PM / Architect / Engineer / QA / Reviewer / Security / Release / Retro with automatic `ledger.jsonl` open & settle |
| **Shared Taskboard & Plan Tree** | Native `team_task_*` + Timeline | Official single source of truth (CAS `expected_revision`); `write_scopes` are advisory only; propagate `Timeline: tree=<id>; tasks=<ids>` |
| **Multi-Window Advisory Soft Locks** | `dsh-hive` `de_ws_*` | Pre-check `de_ws_status()` -> declare `de_ws_declare` (30s TTL, auto-renewed on writes) -> release `de_ws_release({ all: true })` |
| **Cross-Session Spawning & Messaging** | `dsh-hive` `de_session` + `de_broadcast` | `spawn` creates full GUI-visible sessions (`agentPreset` supported; `model` auto-resolves `provider`). **`wake` only guarantees queueing—wait a few seconds and poll `status` to confirm `running`**; verify `presence` before broadcasting |
| **Wrap-Up Memory & Todo Persistence** | `dsh-hive` `memory` + `dtodo` | Subagents never write shared memory directly; orchestrator batches `daily` + `project` in one `memory(action="add", entries=[...])` call |

- **Worktree Concurrency Law**: Native `enter_worktree` **only switches the parent session's working directory**, and `subagent` **has no `cwd` parameter**. For concurrent multi-writer Worktrees, the orchestrator must pre-create worktrees via `git worktree add <abs-path> -b <branch>` and hardcode each worker's **dedicated absolute Worktree path** in its handoff card (`read`/`write`/`edit` via absolute paths, `pwsh` with explicit `workdir`).

---

## 3. Dual-Channel Session Identity & Windows Topology Guards

1. **Dual-Channel Session Identity Verification (Prevents `references/09-anti-patterns-and-lessons.md` F-23)**: (1) Call `de_session({ action: "me" })` in-session to retrieve exact `sessionId`, alias, `cwd`, and active branch; (2) Subprocesses automatically inherit `DSH_SESSION_ID`, so `python scripts/session_id_probe.py [--registry <registry.md>] [--json]` exits `0` with `SESSION_CHANNEL=DSH_SESSION_ID`.
2. **NTFS Junction Topology & Windows Subprocess Guards**: On Windows deployments where `~/.dsh` (and `skills` / `plugins` / `memories`) are NTFS junctions pointing to a unified data directory (`<agent-home>`), standardize on a single canonical path form across all handoff cards in a campaign. Under Windows PowerShell 5.1, avoid unencoded `Get-Content` line counting and bare `>` UTF-16 redirections; verify `EF BB BF` UTF-8 BOM on any edited `.ps1` file; and unset inherited `ELECTRON_RUN_AS_NODE=1` before spawning external standalone Electron GUI apps.

---

## 4. Five-Step Live Runtime Self-Check (Maintainer Diagnostics)

1. Query live boundary & active runs: `GET http://127.0.0.1:<port>/collab-ops/api/boundary` and `/collab-ops/api/snapshot`.
2. Run plugin wiring & facts reconciliation probe inside `<agent-home>/plugins/dsh-hive`: `node tests/apply-probe.mjs` (verify `FAIL 0` and `P11` `familyUnwired`).
3. Inspect live runtime configuration: `GET /collab-ops/api/config` (`writeScopeGate` and `teamMaxConcurrent`).
4. Audit persisted logs under `<agent-home>/logs/collab-ops/`: check latest timestamps on `ledger.jsonl` and `coexistence.jsonl`.
5. Verify skill loader scan compatibility: `node tests/skills.test.ts`.
