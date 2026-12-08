# 09 · Anti-Patterns, Postmortem Lessons & Lifecycle Governance

> **When to read this reference (single-hop)**: Load this document before Tier 3 multi-writer launches to avoid known failure modes, during post-delivery retrospectives, when running `scripts/doc_lifecycle_check.py` to stop document sprawl, or when copying standard templates (`SESSION_STATE`, session registry, `docs/tasks.md`) and dual-track sanitization rules.

---

## 1. Twelve Battle-Tested Multi-Agent Anti-Patterns (`F-xx` Permanent IDs)

> **Immutable Numbering**: `F-xx` identifiers are **permanently frozen and never renumbered** (project-local entries stay archived with original IDs; new cross-project entries increment from `F-32` upward when debugging cost `>= 40m`, state was corrupted, or architectural routing misfired).

- **F-01 · Treating Prompt Rules or Config Intent as Kernel Enforcement (Without Git Snapshots)**
  - *Symptom*: Setting `enforce` in a config file or writing *"do not touch X"* in a prompt while the pre-execute hook is unwired, resulting in silent corruption of shared entrypoints.
  - *Root Cause*: Confusing configuration intent with live hook wiring.
  - *Hard Guard*: Claim hard blocking **only** when `capability=L3b` + `hook.tools/pre-execute=true` + `writeScopeGate=enforce` all hold; otherwise partition directories physically (`L3a`) and verify clean Git snapshots before editing single-point hubs.
- **F-02 · Hardcoding Brittle Absolute Pass Counts in Acceptance Criteria**
  - *Symptom*: Writing *"all 345 assertions pass"* as a permanent gate; adding or retiring one test immediately invalidates the spec.
  - *Root Cause*: Treating a point-in-time metric snapshot as an invariant predicate.
  - *Hard Guard*: Write predicates as `EXIT 0` + `0 FAIL` + baseline delta accounting; attach `as-of` timestamps and exact commands to every metric readout.
- **F-03 · Mixing Windows Junction Entry Paths with Physical Target Paths**
  - *Symptom*: Referencing `<agent-home>/skills` in one task card and its physical data-volume target path in another, causing false out-of-scope alarms or duplicate writes.
  - *Root Cause*: Lexical path prefixes diverge from canonical `realpath` targets across NTFS junctions/symlinks.
  - *Hard Guard*: Standardize on a single path representation across all handoff cards in a campaign; inspect link targets before moving directories; rely on `scripts/scope_check.py`'s lexical-first + `realpath` fallback salvage.
- **F-05 · Unpinned UTF-8 on Windows Subprocess Pipes & PowerShell 5.1 Redirections**
  - *Symptom*: Python CLI tools crash with `UnicodeEncodeError` on CP936 consoles; Windows PowerShell 5.1 `Get-Content` swallows LF bytes under DBCS decoding (undercounting lines), and bare `>` writes UTF-16LE ("binary file" errors).
  - *Root Cause*: Legacy Windows codepages (GBK/CP936) and PowerShell 5.1 defaults.
  - *Hard Guard*: Call `reconfigure(encoding="utf-8")` in Python CLIs; write files as UTF-8 without BOM (**except `.ps1` scripts, which require UTF-8 BOM `EF BB BF`**); avoid unencoded `Get-Content` and bare `>` shell redirection.
- **F-11 · Guessing the Active Host from Static Home Directories (or Freezing Ephemeral Status in Docs)**
  - *Symptom*: On a machine where `~/.dsh` exists, running inside Claude Code or Codex CLI falsely detects `dsh (L3b)` by falling back to `~/.dsh/profiles/`; or hardcoding stale status into static docs.
  - *Root Cause*: Letting dormant filesystem artifacts override live session environment variables.
  - *Hard Guard*: Enforce D1 priority strictly (`explicit --home > ephemeral session env vars [never persistent CODEX_HOME] > cwd markers > unique valid static home`); document live probe commands rather than static snapshots.
- **F-14 · Collapsing `PASS / FAIL / SKIP` by Counting Missing Evidence as Green**
  - *Symptom*: A check script skips every file due to a wrong path filter, exits `0`, and gets reported as *"100% passed"*.
  - *Root Cause*: Omitting explicit `SKIP` and unverified-surface columns.
  - *Hard Guard*: Report `PASS n / FAIL m / SKIP k` separately; **`SKIP` never counts as `PASS`** and must state why and when it will be verified.
- **F-15 · Mistaking Green Offline Fixtures for Live End-to-End Host Wiring**
  - *Symptom*: Unit tests against synthetic temp directories pass 100%, yet the live host fails at boot due to bundle registration or profile mismatches.
  - *Root Cause*: Testing pure functions in isolation without testing host assembly.
  - *Hard Guard*: Include at least one live-process / live-endpoint round-trip check for new integrations, or explicitly downgrade the delivery declaration to list unverified runtime surfaces.
- **F-23 · Cross-Session Identity Bleed in Shared Memory Without Machine Session-ID Verification**
  - *Symptom*: Multiple windows share workspace memory; a new session reads first-person notes from an earlier window and signs commits/ledgers under the wrong agent persona.
  - *Root Cause*: LLMs cannot see GUI window titles and inherit shared narrative context unless anchored by machine env vars.
  - *Hard Guard*: **Authority hierarchy: machine probe (`scripts/session_id_probe.py`) > session registry > memory narrative**. On exit `3` or unmatched IDs, sign `[UNVERIFIED:<id8>]` and append errata rather than rewriting pushed Git commits.
- **F-26 · False-Green Tests After Refactoring Due to Stale Mock Targets**
  - *Symptom*: Moving a function from module A to module B leaves test suites green because `mock.patch` still patches the dead stub in A.
  - *Root Cause*: Mocking physical import locations without negative mutation verification.
  - *Hard Guard*: Perform **negative mutation self-proof** after structural moves (deliberately break the new function body to prove tests fail red, then restore green).
- **F-28 · Parallel Overwrites on Unstubbed Shared Hub Files (& Silent Zero-File Scans)**
  - *Symptom*: Concurrent subagents overwrite each other in `index.ts` / `types.ts`; or a scanner silently checks `0` files after a directory rename and exits `0`.
  - *Root Cause*: Skipping Phase 0 shared-hub stubbing; missing minimum scanned-file assertions.
  - *Hard Guard*: Enforce **Phase 0 Freeze Stubs -> Phase 1 Isolated Subdirectory Concurrency -> Phase 2 Centralized Wiring**; assert `scanned_count >= expected_floor` in directory scanners.
- **F-29 · Updating Summary Counts in Headers Without Reconciling Body Listings**
  - *Symptom*: Document header states *"10 references / completed"* while body tables still list 12 items or stale *"pending"* tags.
  - *Root Cause*: Local edits without full-file grep reconciliation.
  - *Hard Guard*: After changing any count or status label, `grep` the entire file/package to reconcile every occurrence; keep one authoritative location per fact.
- **F-31 · Version-Suffixed Document Sprawl Drowning Out the Authoritative Source**
  - *Symptom*: Directories accumulate `plan-v1.md`, `plan-v2-final.md`, `review-20261110.md` with conflicting numbers so nobody knows which file governs.
  - *Root Cause*: Creating new timestamped event files for living state projections that should be updated in place.
  - *Hard Guard*: Apply the §2 binary lifecycle split before creating any Markdown file and gate directories with `scripts/doc_lifecycle_check.py`.

---

## 2. Document Lifecycle Discipline: Living Projections vs. Historical Events

Before writing any documentation file, classify it via a **strict binary split**: does it represent **current state (Projection)** or **point-in-time history (Event)**?
- **State Projections (Living Docs)**: Architecture overview, `docs/tasks.md`, current module status. Governed by `scripts/doc_lifecycle_check.py`'s three rules: **(A) Cap**: `<= 15` active projections per directory; **(B) Clean Naming**: ban `v\d+`, `final`, `review\d+`, or `-YYYYMMDD` filename suffixes—update in place; **(C) Freshness Anchor**: include an explicit timestamp marker (`as-of`, `updated-at`, or ISO-8601 with `Z` / `[+-]HH:MM`).
- **Historical Events (Immutable Archives)**: Audit reports, postmortems, milestone snapshots. Write directly under `archive/YYYY-MM/` with a date prefix. When cleaning legacy directories, move old event snapshots into `archive/` untouched before consolidating `<= 15` living projections.

```bash
python scripts/doc_lifecycle_check.py --docs <dir> [--max-projections 15] [--max-age-days 30] [--json]
python scripts/doc_lifecycle_check.py --selftest    # --dir is supported as an alias for --docs
```

---

## 3. Operational Thresholds, Copy-Paste Skeletons & Dual-Track Sanitization

### 3.1 Core Empirical Thresholds

| Parameter | Recommended Value | Valid Premise | Degradation Signal & Tuning |
|---|---|---|---|
| **Optimal Parallel Shards** | **`2 – 6` shards** (`2 – 4` writers) | Orthogonal scopes, Phase 0 stubs frozen, verification bandwidth ready | Verification bottleneck or merge churn -> reduce writer concurrency |
| **Ledger Heartbeat TTL** | **`30 minutes`** (`--ttl-minutes 30`) | Standard bounded task unit; long tasks emit periodic heartbeats | Legitimate tasks timing out despite heartbeats -> shorten heartbeat interval or raise TTL |
| **Checkpoint Snapshot Size** | **`1 – 2 screens` (`<= 40` lines)** | Store exact pointers & resume commands only, zero chat transcripts | Needing chat scrollback = missing pointers; >40 lines = transcript bloat |
| **Shared Board Sharding** | **Single-read budget** (`<= 2` lines/entry) | Multi-day multi-session status boards | Read truncation -> shard daily (`board-YYMMDD.md`) and leave a pointer in root board |

### 3.2 Three Copy-Paste Skeletons

```markdown
# Template 1: SESSION_STATE 5-Section Compaction-Proof Checkpoint (flush to disk & keep going)
- Focus: <single primary objective & current phase>
- In-Flight / Exact Breakpoint: <completed items + exact unfinished file path & function/section>
- Pending Decisions: <questions requiring human or lead ruling; or "None">
- Next Action: <exact first command or edit to execute upon resume>
- Environment Pointers: <cwd / active branch & HEAD SHA / baseline metrics; credential locations only, never values>

# Template 2: Multi-Session Identity Registry (prevents F-23 bleed; verified via session_id_probe.py --registry)
| Session ID | Session Alias | Role / Scope Boundary | Verified By | Registered Date |
|---|---|---|---|---|
| <full UUID or >=8-char unique prefix> | <e.g., dev-billing> | <owned module & write_scopes> | <lead/human> | YYYY-MM-DD |

# Template 3: L1 File Taskboard docs/tasks.md (update in place; as-of: YYYY-MM-DDTHH:MMZ)
| ID | Owner | write_scopes | Verification Command & Criterion | Status (pending/in_progress/done/blocked) |
|---|---|---|---|---|
| T-01 | <subagent or session alias> | `src/module-a` | `<cmd> -> EXIT 0` | pending |
```

### 3.3 Dual-Track Sanitization Discipline
1. **Zero-Plaintext-Secrets Redline (Universal, No Exceptions)**: Never write plaintext API keys, tokens, passwords, or private keys into any repository, doc, ledger, or receipt—record only environment variable names or credential vault file pointers.
2. **Identity & Path Sanitization (Public Skills & Open-Source Packages Only)**: Publicly distributed skills and templates must strip personal names and local machine paths (use `<agent-home>`, `/path/to/workspace`, `alice`, `example.com`). **When orchestrating inside a user's own private business repository, use the project's real domain names, module names, and internal paths normally—never misapply public anonymization rules to break private project artifacts.**
