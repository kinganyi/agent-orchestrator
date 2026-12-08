# 05 · Write-Scope Discipline & Git Worktree Guards

> **When to read this reference (single-hop)**: Load this document when defining `write_scopes` for Tier 3 concurrent writers, checking the 3-mode write-scope gate and `de_ws_*` advisory soft locks, running pre-commit `scripts/scope_check.py` audits, or setting up pre-created Git Worktrees and rescuing cross-session branch drift via `git reflog`. This file is the **single authoritative specification for write scopes and multi-writer repository isolation**.

---

## 1. Six Canonical Scope Validity Rules & `.` vs `[]`

A valid write scope is a **workspace-relative path** using forward slashes `/`, stripped of leading/trailing separators, with redundant `/` and `./` collapsed. Both the runtime normalizer (`dsh-hive/src/host/scope-table.ts`) and `scripts/scope_check.py` **loudly reject 6 malformed classes**:
1. **Non-string values** (numbers, objects, `null`);
2. **Empty string `""`**;
3. **Leading or trailing whitespace** (prevents visual spoofing like `" src/a"` vs `"src/a"`);
4. **Embedded NUL bytes (`\u0000`)**;
5. **Absolute paths or Windows drive letters** (leading `/` or `^[a-zA-Z]:`);
6. **Parent-directory traversal segments (`..`)**.

- **`.` (Full Workspace) vs `[]` (Unregistered Writer)**: `["."]` explicitly grants workspace-wide write access (reserved for solo execution or Orchestrator Phase 2 wiring). `[]` means **zero registered write scopes**—under an `enforce` gate, any `write` or `edit` call by an `[]` writer is rejected immediately (`"no write scopes registered"`). (Field naming: task cards and `team_task_*` use `write_scopes`; `ledger.jsonl` `open` rows use `writeScopes` with identical semantics.)

---

## 2. Path-Segment Coverage & Four Violation Kinds

- **Path-Component Matching**: Scope `s` covers target `t` iff `s == "."`, `t == s`, or `t` starts with `s + "/"`. **`src/a` covers `src/a/b.ts` and never covers `src/ab.ts`**. Two scopes overlap iff either covers the other. Comparison keys fold to lowercase on `win32` and stay case-sensitive on POSIX while preserving original display casing. Relative target paths resolve strictly against the session's explicit `cwd` (never silently falling back to the host process's working directory).
- **Four Violation Findings (any match denies under `enforce`)**:
  1. `unresolvable`: Missing session `cwd` for a relative target, or empty/NUL-tainted `file_path`.
  2. `out-of-workspace`: Target resolves outside the workspace root.
  3. `out-of-scope`: Target lies inside the workspace but outside the active writer's declared `write_scopes` (including `[]`).
  4. `overlap`: Target lies inside the writer's scope, **and** overlaps another **active unsettled writer's** declared scope or live soft lock.

---

## 3. Three-Mode Write-Scope Gate & `de_ws_*` Advisory Soft Locks

- **Gate Modes (`writeScopeGate`, superseding legacy `wsCoordEnforceWrite`)**:
  - `off`: Gate bypassed completely.
  - `warn` (**default**): Logs all four finding classes to out-of-band diagnostics while **returning the exact downstream tool response untouched (zero bytes altered in model-visible output)**.
  - `enforce`: Synchronously returns `{ kind: 'deny', reason }` on any finding. **Three Conjunctive Prerequisites**: (1) host `capability == L3b`; (2) `hook.tools/pre-execute == true` is actively wired; (3) live config equals `enforce`. **Physical Boundary**: The gate **only intercepts `write` and `edit` tool calls**—it cannot block shell redirections, external formatters, or manual edits.
- **`de_ws_*` Soft-Lock Protocol**: Before modifying shared repos across windows, call `de_ws_status()` (no args) to inspect active sessions -> call `de_ws_declare({ targets: [{ path, note }], ttlSeconds })` before writing (30s default TTL, auto-refreshed on every write, max 300s; yield immediately if conflicts appear) -> call `de_ws_release({ all: true })` upon completion.

---

## 4. Pre-Commit Verification: `scripts/scope_check.py`

```bash
python scripts/scope_check.py --owner kou-a --scope src/billing --target src/billing/export.ts
python scripts/scope_check.py --owner kou-a --table scopes.json --target src/billing/export.ts
python scripts/scope_check.py --owner 3e123208 --ledger ~/.dsh/logs/collab-ops/ledger.jsonl --ttl-minutes 30 --target src/a.ts --json
python scripts/scope_check.py --selftest
```

- **Exit Codes**: `0` = clean; `1` = out-of-scope or overlap violation; `2` = mutually exclusive CLI flags or missing input file; `3` = malformed scope entry or corrupted table.
- **Two False-Positive Eliminators**: (1) **Exact `runId` Settlement Accounting (`--ledger`)**: Filters out `settle`d or `--ttl-minutes`-expired `runId`s *before* aggregating active scopes per `by` owner—eliminating permanent ghost overlaps from finished runs. (2) **Windows Junction Alias Salvage**: Primary checks stay purely lexical, falling back to ancestor `realpath` canonicalization **only when lexical comparison flags `outside` on an existing disk path**, preventing false alarms when `<agent-home>/skills` junctions point to a separate data volume (`references/09-anti-patterns-and-lessons.md` F-03).

---

## 5. Pre-Created Git Worktrees & Cross-Session `reflog` Branch Rescue

1. **Four-Step Pre-Created Worktree Workflow**: Because DSH `enter_worktree` mutates only the parent session and `subagent` accepts no `cwd` parameter, heavy Tier 3 concurrency must: (1) freeze Phase 0 interface stubs on mainline, then run `git worktree add ../wt-<module> -b feat/<module>` to create N isolated checkouts; (2) hardcode each worker's **absolute Worktree path** in its handoff card (all file operations use that absolute path, shell calls pass `workdir`); (3) re-run unit suites and merge via `--no-ff` in Phase 2; (4) clean up via `git worktree remove` + `git worktree prune`.
2. **Same-Worktree Anti-Drift Guards & Four-Step `reflog` Rescue**:
   - **Prevention**: Forbid workers from running `git checkout/commit/reset/add -A`; verify `git branch --show-current && git status -sb` immediately before committing; stage exact file paths only; verify `git log -1 --oneline && git branch -vv` right after committing.
   - **Cross-Branch Drift Rescue (Never `reset --hard`)**: If a sibling session switched branches right before your commit landed on the wrong branch: (1) run `git reflog -n 15` to pinpoint the branch-switch timestamp and mislanded commit `<sha>`; (2) run `git log <intended-branch>..<wrong-branch> --oneline` to verify whether any other session's unique commits exist; (3) checkout `<intended-branch>` and recover `<sha>` via `git cherry-pick <sha>` (or `--ff-only`); (4) once confirmed `<sha>` was the sole extra tip commit on `<wrong-branch>`, notify the sibling session, reset the pointer cleanly via `git branch -f <wrong-branch> <prior-base-sha>`, and audit both tips with `git log -2`.
