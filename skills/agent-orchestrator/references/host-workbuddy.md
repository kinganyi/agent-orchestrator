# host-workbuddy · WorkBuddy Host Adapter

> **When to read this reference (single-hop)**: Load this document when D1 detects `host='workbuddy'` (or when coordinating across WorkBuddy windows and subagents) to confirm `PreToolUse` hook enforcement boundaries, the 5-step `CODEBUDDY_SESSION_ID` anti-bleed identity protocol, and cross-system read-only isolation rules.

---

## 1. Capability Ruling: Engine Hooks Reach `L3b`, Default Deployments Cap at `L3a`

- **`capability = L3b`**: Project-level `.codebuddy/settings.local.json` supports `PreToolUse` hook execution. Returning **`exit 2`** from a validation script synchronously blocks the tool call (verified across both `Bash` and `Write`, streaming `stderr` back to the model immediately without restarting the client; re-verify after major client upgrades).
- **`enforcement = unknown` -> Default `effective = L3a`**: Standard workspaces neither ship a pre-wired write-scope hook nor emit `boundary.json`. **Never claim hard kernel write blocking on a default WorkBuddy workspace.** Upgrade locally to `L3b` only after configuring a named `.codebuddy` scope-check hook and proving a live `exit 2` denial. Until then, prevent overwrites via **Phase 0 shared-hub stubbing + disjoint `write_scopes` + pre-commit `scripts/scope_check.py` + Git history**.

---

## 2. Four-Stage D1 Detection (Zero False Positives on Co-Installed DSH Machines)

On machines running both DSH and WorkBuddy, `scripts/probe_host.py` and `scripts/probe_host.ps1` prevent accidental fallback into `~/.dsh` via four deterministic stages (resolving `USERPROFILE`/`HOME` identically across runtimes):
1. **Explicit `--home` / `-Home` (Priority 1)**: Scans only the passed directory for the 8 WorkBuddy fingerprint markers (`>= 3` matches -> `workbuddy`; `1–2` matches -> `generic` with an `unknowns` hint).
2. **Active Session Environment Short-Circuit (Priority 2)**: WorkBuddy injects `CODEBUDDY_SESSION_ID` (and `CODEBUDDY_CONFIG_DIR`) into child processes, locking `host='workbuddy'` immediately and resolving home from `CODEBUDDY_CONFIG_DIR` or `~/.workbuddy`.
3. **Three-Surface Fingerprint Scan (Priority 3)**: Without `--home` or session env vars, scans `(cwd, dirname(cwd), ~)` for `USER.md`, `SOUL.md`, `MEMORY.md`, `BOOTSTRAP.md`, `AGENTS.md`, `TOOLS.md`, `.learnings`, and `工作空间记忆`. Matching `>= 3` markers selects `workbuddy` (`1–2` matches log a note if Priority 4 resolves to `generic`).
4. **Unique Valid Static Home Fallback (Priority 4)**: Evaluates `~/.dsh/profiles` on equal footing against a non-empty `~/.workbuddy` (containing fingerprint markers or `skills`/`config.json`/`daily`/`notes`). Empty uninstall remnants are ignored; if only one valid home exists it wins, and if both coexist the probe conservatively reports `generic`.

---

## 3. Five-Step `CODEBUDDY_SESSION_ID` Identity Anti-Bleed Protocol (Prevents F-23)

When multiple GUI windows share workspace memory, models cannot read window titles and easily mistake an earlier window's first-person notes in `MEMORY.md` for their own identity. Before signing shared ledgers, boards, or memory files, run all five steps:
1. **Machine Probe Lookup**: Execute `python scripts/session_id_probe.py --registry <session-registry.md> [--json]` (reads `CODEBUDDY_SESSION_ID`, strips prefixes, and matches exact UUIDs or unique `>= 8`-char prefixes, halting on ambiguous multi-row hits).
2. **Matched Row**: Sign strictly using the registered session alias and role boundary.
3. **Unmatched or Missing Channel (Exit `3`)**: Sign explicitly as **`[UNVERIFIED:<id-prefix-8>]`** and request registration—**never borrow historical role names mentioned in memory prose**.
4. **Own-Row Exclusivity**: Read before writing shared registries or daily-sharded boards (see `references/09-anti-patterns-and-lessons.md` §3), mutating only your session's row.
5. **Append-Only Errata**: If an earlier entry was misattributed, append an errata line referencing the true machine session ID rather than rewriting pushed Git history.

---

## 4. Pointer-Separated Memory & Cross-System Read-Only Bridge

1. **v2 Pointer-Separated Memory**: Because `MEMORY.md` has a finite client injection budget (front-load critical rulings), keep only status lines, hard invariants, and relative pointers in `MEMORY.md`; push deep docs into `notes/`, postmortems into `.learnings/`, and shard multi-day coordination boards by date (`board-YYMMDD.md`).
2. **Subagent No-Memory-Write & Cross-System Read-Only Rule**: Subagents obey the Four Hard Redlines and return `<=15-line` receipts so the orchestrator updates shared memory centrally. When bridging across distinct agent ecosystems (e.g., an external harness reading a WorkBuddy workspace or an external code repo), enforce **strict owner-only writes: foreign workspaces and external codebases stay read-only**.
