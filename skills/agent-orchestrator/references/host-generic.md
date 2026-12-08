# host-generic · Universal Host Adapter (Claude Code / Codex CLI / Generic L2–L0)

> **When to read this reference (single-hop)**: Load this document when `probe_host` reports `host='generic'` (covering Claude Code, OpenAI Codex CLI, IDE agent harnesses, and chat-only sandboxes), or when a corrupted boundary report forces a conservative `L2 / L1 / L0` fallback loop.

---

## 1. Claude Code Adapter (`Task` Fan-Out + `PreToolUse` Promotion to Local `L3b`)

Under the strict ternary `host` enum of `collab-ops/boundary@1`, Claude Code maps to `host='generic'` (D1 locks `'generic'` immediately upon seeing active session variables `CLAUDECODE` or `CLAUDE_CODE_ENTRYPOINT`, preventing false fallback into any co-installed `~/.dsh`):
- **Default Tier & Scheduling**: With native `Task` subagents and shell access, Claude Code defaults to **`L2`**. For Tier 1 read-only fan-out (search, audit, zero-bias blind review), spawn multiple `Task` calls concurrently in a single turn with zero pre-flight probing. For Tier 3 multi-writer work, complete Phase 0 shared-hub stubbing first (`SKILL.md` §3), pre-create isolated checkouts via `git worktree add ../wt-<module> -b feat/<module>`, and hardcode each worker's **dedicated absolute Worktree path** inside its `Task` prompt.
- **Promoting to Local `L3b` via `PreToolUse` Hooks**: Wire a scope guard under `hooks.PreToolUse` (`matcher: "Write|Edit|MultiEdit"`) in `.claude/settings.local.json` that parses `file_path` from `stdin` JSON and invokes `python scripts/scope_check.py`. Valid writes exit `0`; out-of-scope or overlapping writes print the violation reason to `stderr` and return **`exit 2`** (Claude Code intercepts exit `2`, blocks the file mutation, and feeds `stderr` back to the model for self-correction). Because `Bash` is not covered by `Write|Edit` matchers, handoff cards must still forbid shell-redirection file writes.

---

## 2. OpenAI Codex CLI Adapter (OS Sandbox Isolation + Worktree Sharding)

Codex CLI likewise maps to `host='generic'` in boundary reports:
- **D1 Ephemeral Session Variable Guard**: Developer workstations often define `CODEX_HOME` permanently in system/user environment variables to point at the CLI binary installation. Therefore, detecting an active Codex CLI session **must check only ephemeral session variables (`CODEX_SANDBOX`, `CODEX_THREAD_ID`, `CODEX_CI`)**—never persistent `CODEX_HOME`.
- **OS-Level Sandbox & Worktree Sharding**:
  1. **Zero-Risk Read-Only Fan-Out / Blind Review**: Launch review workers in `--sandbox read-only` mode so the OS kernel blocks every filesystem write syscall.
  2. **Multi-Writer Worktree Sharding**: A standalone Codex session without subagent tools operates at **`L1`**. When an external orchestrator or multi-terminal setup runs concurrent `workspace-write` Codex instances (`L2`), **start each instance with its own pre-created Git Worktree directory as its process `cwd`**. Each instance's OS `workspace-write` jail is then physically confined to its own Worktree subtree, making cross-worker file clobbering impossible. Run `python scripts/scope_check.py` and `git diff --stat` before merging back to mainline.

---

## 3. Generic `L2 / L1 / L0` Safe Degradation Matrix

| Effective Tier | Diagnostic Signature | Standard Coordination Loop | Forbidden Over-Promises |
|---|---|---|---|
| **Generic `L2`** | Native subagent or taskboard tools present; no pre-execute deny hook | Self-contained handoff cards (`SKILL.md` §4) + Phase 0/1/2 shared-hub decoupling + pre-commit `scripts/scope_check.py` | Never claim *"taskboard scope entries act as mutex file locks"* |
| **Generic `L1`** | Shell execution available; no subagent or native taskboard tools | Maintain `docs/tasks.md` in place (template in `references/09-anti-patterns-and-lessons.md` §3): claim rows with `write_scopes`, shard boards daily across multi-day runs, dual-check Git branch + run `scripts/scope_check.py` pre-commit | Never claim *"post-hoc check scripts prevent real-time concurrent overwrites"* (Git commits + exact path staging are your real safety net) |
| **Generic `L0`** | Pure chat: no shell, no file-write tools, no subagents | **State upfront in sentence 1 that multi-agent concurrency is unsupported**; execute as a single-threaded ordered checklist and emit 5-section `SESSION_STATE` checkpoints (`references/09-anti-patterns-and-lessons.md` §3) | **Never claim *"running multi-agent parallel workers"* or *"verified via automated check scripts"*** |

- **Mandatory Escape Hatch When Probes Fail**: Whenever shell confinement causes `probe_host` to exit `3` or fail to launch, walk through the **Five Manual Fallback Prompts** in `references/02-host-probing-protocol.md` §4 with the user, keeping every unconfirmed item at its conservative default in `unknowns`.
