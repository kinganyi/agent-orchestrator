# 03 · Campaign Orchestration SOP

> **When to read this reference (single-hop)**: Load this document when launching Tier 2 / Tier 3 multi-agent campaigns, decoupling shared hub files across parallel workers, executing partial-failure rollback when a worker stalls or breaches scope, or issuing layered verification declarations and zero-bias blind review cards.

---

## 1. Seven-Step Campaign Orchestration Backbone

### Step 1 · Risk Tiering & Boundary Probing
- **Tier 1 (Read-Only Fan-Out)**: Zero disk writes -> skip host probing and capability disclaimers; jump straight to Step 4 and dispatch parallel read-only `subagent` workers.
- **Tier 2 (Sequential Relay)**: At most `1` active writer at any moment -> skip concurrency lock probes; enforce verbatim full-artifact handoffs across stages.
- **Tier 3 (Concurrent Multi-Writer / Multi-Window Same-Repo)**: Run `python scripts/probe_host.py --human` to confirm `effective` tier (see `references/02-host-probing-protocol.md`), inspect/declare `de_ws_*` soft locks if available, run `python scripts/session_id_probe.py` before writing shared ledgers, and state a concise 2–3 line enforcement boundary note.

### Step 2 · Decide Whether to Parallelize (Three-Gate Conjunctive Test)
Launch concurrent writers **only when all three conditions hold simultaneously**; if any single condition fails, stay single-threaded or use a sequential relay, and document why in your initial plan:
1. **Orthogonal Write Scopes**: Pairwise intersection of all workers' target write paths **must equal `∅`** (after extracting shared hubs via §2).
2. **Implementation-Grade Contract Frozen**: Interface signatures, file manifests, and reproducible verification commands exist on disk (never parallelize exploratory ambiguity).
3. **Volume Clears Coordination Breakeven**: Empirically **`2–6` independent work units** with enough orchestrator bandwidth to re-run checks (fix single-file edits solo).

### Step 3 · Task Specification & Phase 0 Stubbing
Every task spec defines five elements: **File Manifest (allowed `write_scopes` vs read-only refs) + Verification Tier + Reproducible Command + Shared Conventions + Dependencies (`blocked_by`)**. Acceptance criteria must assert **`EXIT 0` + `0 FAIL` + baseline delta accounting**—never hardcode brittle absolute pass counts (see `references/09-anti-patterns-and-lessons.md` F-02).

### Step 4 · Self-Contained Handoff Card Dispatch
Dispatch via the `SKILL.md` §4 template (mirroring onto `team_task_*` or `docs/tasks.md` when active): (1) paste frozen contracts verbatim—never summarize; (2) every writer must receive a non-empty `write_scopes` array (`[]` is hard-denied under `enforce`); (3) once parallel subagents are dispatched and no independent local work remains, **end your turn immediately and wait for completion events—never `sleep`-poll**.

### Step 5 · Execution & Mid-Flight Escalation Circuit Breaker
Maintain single-writer exclusivity per file at every instant. If a read-only subagent discovers mid-flight that source edits are needed, it triggers the **Mid-Flight Escalation Circuit Breaker**: stop immediately, write zero bytes, and return `BLOCKED` for orchestrator tier escalation.

### Step 6 · Independent Re-Verification & Zero-Bias Blind Review
- **Firsthand Re-Execution**: The orchestrator or QA agent must re-run verification commands firsthand and inspect exit codes—never trust worker self-reports at face value.
- **Zero-Bias Independent Blind Review**: Pass the reviewer (`team_reviewer` or a fresh `subagent`) **only artifact paths + acceptance criteria**. Strip all implementer design rationales, summaries, and self-justifications so the reviewer inspects actual artifacts unanchored.

### Step 7 · Settlement, Cleanup & Projection Archival
If `ledger.jsonl` is active, run `python scripts/ledger_check.py` to confirm `error=0` (report unsettled runs honestly; **never fabricate manual settlement lines**, see `references/04-ledger-and-terminal-states.md`). Call `de_ws_release({ all: true })`, prune temporary Git Worktrees, and update living projections in place (§5).

---

## 2. Two-Phase Shared-Hub Decoupling (`Phase 0 -> Phase 1 -> Phase 2`)

Example: building `billing` and `audit` modules concurrently when both touch `src/types.ts` and `src/router.ts`:
1. **Phase 0 (Freeze Interface Stubs)**: Orchestrator edits `package.json` and `src/types.ts` in one place, committing/flushing shared DTOs and function signatures to disk.
2. **Phase 1 (Isolated Subdirectory Concurrency)**: Worker A gets `write_scopes: ["src/billing", "tests/billing"]`; Worker B gets `write_scopes: ["src/audit", "tests/audit"]`. Both treat `src/types.ts` and `src/router.ts` as **strictly read-only**. If a signature lacks a field, the worker uses a local adapter type and requests the extension under `Blockers / Interface Requests` in its receipt.
3. **Phase 2 (Centralized Wiring)**: After collecting all receipts, the orchestrator edits `src/types.ts` and `src/router.ts` centrally to wire routes/exports, then runs full typecheck and integration suites firsthand.

---

## 3. Partial-Failure / Timeout / Scope-Breach: Four-Step Surgical Rollback SOP

When parallel workers A and B succeed while Worker C times out, crashes, or dirties out-of-scope files:
1. **Immediate In-Flight Halt**: Call `interrupt_agent({ agent: "<C>" })` (or `job_kill` for background jobs) so C stops mutating disk immediately.
2. **Blast-Radius Triage**: Run `git status --porcelain`, `git diff --name-only`, and `python scripts/scope_check.py` against all three task cards to partition changes into: **(1) clean A/B deliverables**, **(2) partial files inside C's scope**, and **(3) out-of-scope shared files dirtied by C**.
3. **Surgical Recovery (Never Run `git reset --hard`)**:
   - **Dedicated Worktree Mode**: Run `git worktree remove --force <path-to-wt-C>` and delete C's temporary branch. Workers A and B remain untouched.
   - **Shared Working-Tree Mode**: **Never run `git reset --hard` or pathless `git checkout .`** (which destroys A and B's uncommitted work). Protect A/B paths first, then revert **only C's dirty tracked paths** via `git checkout -- <C-tracked-paths>` and remove C's verified untracked files individually.
4. **Single-Retry Circuit Breaker**: Clarify the task card ambiguity and **re-dispatch at most `1` time**. If C fails again, trip the circuit breaker and finish C's scope solo in the orchestrator.

---

## 4. Five-Field Layered Verification Declaration Contract

Verification scales across four tiers: **L1 Inner-Loop Unit** (targeted tests + negative mutation proof) -> **L2 Module Integration Gate** (Phase 2 wiring + `scope_check.py`) -> **L3 Mainline Merge Gate** (full test suite + build) -> **L4 Release / Security Gate** (live-process E2E mandatory whenever auth, secrets, schema migrations, or `>=3` modules are touched). Every delivery includes five fields:
1. **Verification Tier Reached**: Which of L1–L4 ran and whether L4 escalation triggered.
2. **Exact Command & Exit Code**: `` `<command>` -> EXIT <code> `` with `PASS / FAIL` counts.
3. **Negative Mutation Self-Proof**: What bad input proved new assertions fail red while the unmutated control passes green.
4. **Explicit `SKIP` Disclosure**: Unrun tiers and concrete reasons (**`SKIP` is never counted as `PASS`**).
5. **Tree Snapshot Anchor**: `ISO-8601 timestamp + cwd + active branch / HEAD SHA`.

---

## 5. Minimum Artifact Manifest (In-Place Projections vs Append-Only Events)

| # | Artifact | Owner | Location | Lifecycle Action (see `references/09-anti-patterns-and-lessons.md` §2) |
|---|---|---|---|---|
| 1 | Risk tier ruling & Tier 3 boundary note | Orchestrator | Opening turn / task spec header | **In-place update** (no duplicate files) |
| 2 | Task spec & handoff cards (`write_scopes`) | Orchestrator | Native taskboard or `docs/tasks.md` | **In-place update** (single file with `as-of`) |
| 3 | Run ledger events (`open`/`heartbeat`/`settle`) | Runtime | `<agent-home>/logs/collab-ops/ledger.jsonl` | **Append-only event stream** (never hand-edit) |
| 4 | Verification metrics & 5-field declaration | Verifier | Delivery summary / taskboard status | **In-place update** (no `-v2` copies) |
| 5 | Zero-bias blind review report | Reviewer | Turn response or `archive/YYYY-MM/` | **Dated event archive** (under `archive/`) |
| 6 | Cross-project reusable postmortem (`F-xx`) | Retro / Lead | `.learnings/` or `09-anti-patterns-and-lessons.md` | **Append-only entry** (monotonic IDs, never renumber) |
