# 04 · Run Ledger & Terminal State Contract

> **When to read this reference (single-hop)**: Load this document when diagnosing "zombie delegations" (roles stuck showing busy), verifying the `ledger.jsonl` v2 event schema and terminal state machine, running `scripts/ledger_check.py` at campaign wrap-up, or clarifying single-source-of-truth boundaries between the run ledger and native host taskboards. (For write-scope enforcement, see `references/05-write-scope-and-git-guard.md`.)

---

## 1. Core Mandate: Eliminate Zombie Runs & Fake Manual Settlements

In asynchronous multi-agent delegation, recording `open` without guaranteeing a paired `settle` causes two systemic failures: **zombie runs** (concurrency throttlers think a specialist slot is permanently busy) and **fake manual settlements** (humans or agents hand-appending fake `"done"` / `"failed"` rows to clear the board, erasing forensic evidence of process kills or crashes).
- **Hard Invariant**: Terminal `settle` rows may **only** be written automatically by the **execution runtime callback** or the **background TTL sweeper**. Humans and AI agents run `scripts/ledger_check.py` to audit and report anomalies—**never manually append or edit settlement lines**.

---

## 2. Ledger Storage & v2 Append-Only Event Stream Schema

- **Active Ledger (v2)**: `$DSH_HOME/logs/collab-ops/ledger.jsonl` (`$DSH_HOME` falls back to `~/.dsh`; never fall back to relative cwd `.`).
- **Legacy Ledger (v1, read-only archive)**: `$DSH_HOME/logs/software-team.jsonl`—never mutate, never append, and never backfill synthetic `runId`s into v2.

### 2.1 Three v2 JSONL Event Shapes

Every `runId` emits exactly `1` `open` row, `0..N` `heartbeat` rows, and eventually **at most `1`** `settle` row:

| Event | Discriminator | Required Payload Fields | Optional Fields |
|---|---|---|---|
| **Open (`open`)** | `v:2`, `event:"open"` | `ts` (ISO UTC), `runId`, `role`, `by` (short caller ID), `task`, `status` (`"assigned"` \| `"assigned(background)"`), `kind` (`"foreground"` \| `"background"`) | `writeScopes` (`string[]`), `jobId` |
| **Heartbeat (`heartbeat`)** | `v:2`, `event:"heartbeat"` | `ts`, `runId` | None (refreshes liveness timestamp for `runId`) |
| **Settle (`settle`)** | `v:2`, `event:"settle"` | `ts`, `runId`, `status` (**5-value terminal enum**), `cause` (non-empty human reason) | None |

- **Five Terminal States**: `done` (deliverable completed), `failed` (runtime error or gate failure), `cancelled` (interrupted/aborted), `timedout` (reaped by sweeper after heartbeat TTL expiry), and `abandoned` (reserved protocol state). Terminal status writes directly into `status` (no separate `terminal` key); latest liveness is derived from the most recent event `ts` for that `runId`.

```json
{"v":2,"event":"open","ts":"2026-12-08T04:00:00.000Z","runId":"run-0192","role":"engineer","by":"3e123208","task":"Build billing export","status":"assigned(background)","kind":"background","writeScopes":["src/billing"]}
{"v":2,"event":"heartbeat","ts":"2026-12-08T04:05:00.000Z","runId":"run-0192"}
{"v":2,"event":"settle","ts":"2026-12-08T04:11:20.000Z","runId":"run-0192","status":"done","cause":"Delivered 2 files, unit tests EXIT 0"}
```

---

## 3. Terminal State Invariants (I1–I3) & 30-Minute Heartbeat Window

> Here `I1–I3` denote **run-ledger domain invariants** (numbered independently from plugin wiring probes).

- **I1 (Bounded Liveness & Reaping)**: Every unsettled `runId` must emit heartbeats within the TTL window; stale runs are automatically reaped as `timedout` by a 60-second background sweeper (default `ttlMs = 30 minutes`; long jobs stay alive via periodic heartbeats—see `references/09-anti-patterns-and-lessons.md` §3). Concurrency throttling counts **only unsettled runs with fresh heartbeats inside TTL**, preventing dead sessions from deadlocking role capacity.
- **I2 (Unique Idempotent Settlement)**: `runId` is globally unique, and the count of `settle` rows per `runId` satisfies `count(settle) in {0, 1}`.
- **I3 (No Manual Balancing & Read-Only `legacy` Classification)**: Pre-v2 rows lacking `runId` (missing `by` tolerated as `'unknown'`), rows whose `task` starts with legacy manual settlement prefixes (`结算：`), or rows with `cause == "manual-settlement"` are bucketed separately under `legacy` for read-only audit without rewriting history.

---

## 4. Single-Source-of-Truth Split with Native Host Taskboards

When native host coordination (such as official Agent Teams `team_task_*`) is active (see full P1–P8 rules in `references/06-coexistence-protocol.md`):
- **Agent Tree, Task Cards & Task Completion Status**: **Host-native event projections** are the sole source of truth and are consumed read-only. On any state disagreement, **official state wins unconditionally** (extensions log a `divergence` warning and never overwrite official state).
- **Execution `runId` Lifecycle, Terminal `cause`, Heartbeats & TTL Reaping**: **`ledger.jsonl`** is the source of truth, supplying runtime forensic telemetry that native taskboards do not model.

---

## 5. Ledger Health Audit: `scripts/ledger_check.py`

```bash
python scripts/ledger_check.py [--ledger <path>] [--home <dir>] [--ttl-minutes 30] [--now <iso>] [--json]
python scripts/ledger_check.py --strict    # Treat in-flight runs inside TTL (warn > 0) as exit 1
python scripts/ledger_check.py --selftest
```

- **Exit Codes**:
  - `0` = zero hard violations (`error == 0`; note that `warn` or `legacy` may be non-zero, and **a missing or 0-line ledger also exits `0` while printing `checked: false`—an empty ledger means zero evidence, never "verified healthy"**).
  - `1` = hard invariant violation (TTL-expired unsettled run, duplicate/orphan `settle`, invalid state enum, out-of-order timestamps) or `warn > 0` under `--strict`.
  - `2` = invalid CLI arguments.
- **Scope Note**: `ledger_check.py` audits persisted `ledger.jsonl` streams. Campaigns using bare `subagent` calls (which do not write `team_*` ledger rows) close out by reconciling each worker's `<=15-line` receipt against the orchestrator's task checklist.
