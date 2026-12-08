# 02 · Host Probing Protocol

> **When to read this reference (single-hop)**: Load this document when entering **Tier 3 (Concurrent Multi-Writer / Multi-Window Same-Repo)** to run `probe_host`, troubleshooting host detection on machines where multiple agent harnesses coexist, inspecting `collab-ops/boundary@1` payloads, or applying the 5-rung degradation ladder. **Tier 1 (Read-Only Fan-Out) skips this protocol.**

---

## 1. Five Probing Dimensions (D1–D5) & Four-Stage D1 Priority Chain

| Dim | Target Field | Ruling Basis | Collector |
|---|---|---|---|
| **D1** | `host: 'dsh' \| 'workbuddy' \| 'generic'` | Four-stage priority chain below (strict ternary enum) | Probe script |
| **D2** | `shell: 'none' \| 'restricted' \| 'full'` | `pwsh`/`powershell` on `PATH` -> `'full'`; POSIX shell only -> `'restricted'`; neither -> `'none'` | Probe script |
| **D3** | `taskboard: 'official' \| 'file' \| 'none'` | Script checks `<cwd>/docs/tasks.md` (`'file'`); model upgrades to `'official'` if native task tools exist | Script + Model |
| **D4** | `intercept: 'hard' \| 'none' \| 'unknown'` | Hooks cannot be blind-probed externally; **read exclusively from plugin-written `boundary.json`** (`'unknown'` otherwise) | Plugin self-report |
| **D5** | `skillctl: 'writable' \| 'readonly' \| 'unknown'` | Read-only stat/attribute check on skill root (never write scratch test files into `<skillsRoot>`) | Probe script |

### 1.1 Four-Stage D1 Priority Chain (Preventing Co-Installed Host Misdetection)
1. **Explicit `--home` / `-Home` (Priority 1)**: Evaluates *only* the supplied directory (`profiles/` present -> `dsh`; `>=3` of the 8 WorkBuddy markers -> `workbuddy`; otherwise `generic`, logging a hint in `unknowns` if `1-2` markers match). Parent process env vars are ignored so offline test fixtures stay deterministic.
2. **Active Inner-Session Environment Variables (Priority 2)**:
   - `CODEBUDDY_SESSION_ID` or `CODEBUDDY_CONFIG_DIR` non-empty -> `workbuddy`.
   - `CODEX_SANDBOX` / `CODEX_THREAD_ID` / `CODEX_CI` (**ephemeral session variables only—never match persistent Windows `CODEX_HOME`**) or `CLAUDECODE` / `CLAUDE_CODE_ENTRYPOINT` non-empty -> lock `generic` immediately (**never fall back to `~/.dsh`**).
   - `DSH_SESSION_ID` / `DSH_SHELL` / `DSH_AGENT_ID` / `DSH_HOME` non-empty -> `dsh`.
3. **Workspace & User-Root Fingerprint Scan (Priority 3)**: Scans `(cwd, dirname(cwd), ~)` in order for the 8 WorkBuddy markers (`USER.md`, `SOUL.md`, `MEMORY.md`, `BOOTSTRAP.md`, `AGENTS.md`, `TOOLS.md`, `.learnings`, `工作空间记忆`). Matching `>=3` markers in any location selects `workbuddy` (`1-2` matches record an `unknowns` note if Priority 4 still resolves to `generic`).
4. **Unique Valid Static Home Fallback (Priority 4)**: When no active session env vars exist, checks `~/.dsh/profiles` against a non-empty `~/.workbuddy` (having markers or `skills`/`config.json`/`daily`/`notes`). Selects the host only if **exactly one** valid home exists (empty uninstall directories are ignored); if both coexist, conservatively falls back to `generic`.

### 1.2 Unaligned `app.asar` Direct Read & Self-Consumption Guard
- **Unaligned `app.asar` Read**: Electron's ASAR header Pickle already includes padding and concatenates payload bytes immediately. The probe reads `package.json` directly at `8 + pickle_len + offset` (without extra 4-byte alignment rounding) to extract exact desktop runtime versions (`hostVersionSource='app-asar'`).
- **Self-Consumption & Overwrite Guard**: When reading `<agent-home>/logs/collab-ops/boundary.json`, if `generatedBy` starts with the probe generator prefix (`agent-orchestrator/probe_host` or legacy `multi-agent-collaboration-anyi/probe_host`), the probe ignores it as an ungenerated plugin report rather than flagging schema corruption. Passing `--out` / `-Out` pointing (after `realpath` + case folding) to that reserved `boundary.json` path is **hard-rejected with exit code `1`**.

---

## 2. Dual Isomorphic Probe CLIs & Exit Codes (`0 / 1 / 3`)

```bash
python scripts/probe_host.py [--human] [--json] [--home <dir>] [--cwd <dir>] [--out <file>]
powershell -NoProfile -File scripts/probe_host.ps1 [-Human] [-Json] [-Home <dir>] [-Cwd <dir>] [-Out <file>]
```

- **Streams & Encoding**: JSON prints to `stdout` by default without touching disk (`--json` / `-Json` is idempotent). `--human` / `-Human` emits a fixed 4-line human summary at the top of `stderr`. `scripts/probe_host.ps1` itself must retain a UTF-8 BOM (`EF BB BF`) for Windows PowerShell 5.1 compatibility, whereas `--out` / `-Out` writes UTF-8 **without** BOM (missing parent directory exits `3`).
- **Exit Codes (no exit `2`)**: `0` = probe completed (verify `selfCheck.ok === true`); `1` = invalid CLI arguments, non-existent `--home`, or `--out` targeting reserved `boundary.json`; `3` = read/write failure -> switch to the 5 manual fallback prompts (§4).
- **Cross-Runtime Isomorphism**: Given identical inputs, `.py` and `.ps1` produce identical `levels`, `evidence`, `degradations`, `selfCheck`, `provenance.fields` ordering, and human summary lines 2–4.

---

## 3. `collab-ops/boundary@1` Schema & Sample Payload

- **Core Fields**: `schema` (`'collab-ops/boundary@1'`), `generatedAt` (7-day TTL, 5-minute future skew tolerance), `generatedBy`, `host` / `hostVersion` / `hostVersionSource`, `levels` (see `references/01-capability-levels-and-host-matrix.md` §2), `evidence` (5 `tool.*` keys + 4 structural keys; plugin keys default to `'unknown'` when `evidenceSource='none'`), `config` (`coexistence` / `writeScopeGate` / `writeScopeGateSource`), `unknowns`, `degradations`, and `selfCheck`.

```json
{
  "schema": "collab-ops/boundary@1",
  "generatedAt": "2026-12-08T04:15:00Z",
  "generatedBy": "agent-orchestrator/probe_host.py",
  "host": "dsh",
  "hostVersion": "0.2.3-alpha.2",
  "hostVersionSource": "app-asar",
  "levels": { "capability": "L3b", "enforcement": "unknown", "effective": "L3a" },
  "evidence": {
    "tool.memory": "unknown", "tool.skill_manage": "unknown", "tool.dtodo": "unknown",
    "tool.memory_suggest": "unknown", "tool.memory_review_status": "unknown",
    "hook.tools/pre-execute": "unknown", "service.agentTeams": "unknown",
    "shell.pwsh": true, "skillctl": "writable"
  },
  "evidenceSource": "none",
  "config": { "coexistence": "auto", "writeScopeGate": "warn", "writeScopeGateSource": "plugin-default" },
  "unknowns": ["Plugin boundary.json not found: D4 pre-execute hook can only be self-reported by the host plugin; treated as unknown."],
  "degradations": ["writeScopeGate=warn: write scopes emit warnings only, no hard deny", "No active kernel gate detected (hook.tools/pre-execute unavailable): write scopes are advisory; operating at L3a"],
  "selfCheck": { "ok": true, "lines": ["effective L3a <= L3a (capability L3b / enforcement unknown)"], "problems": [] }
}
```

---

## 4. Five-Rung Degradation Ladder & Five Manual Fallback Prompts

| Rung | Failure / Anomaly Condition | Mandatory Fallback Action |
|---|---|---|
| **1** | **Probe script cannot execute** (no shell, missing runtime, sandbox block, or exit `3`) | Run the **Five Manual Fallback Prompts** below; unanswered items stay `'unknown'`—never assume optimistic defaults |
| **2** | `boundary.json` **missing** (or probe-generated shell ignored) | On `host=dsh`, `capability=L3b` + `enforcement=unknown` -> **cap `effective` at `L3a`** and state write scopes are advisory |
| **3** | `boundary.json` **stale** (`> 7 days` old, or `> 5 minutes` in the future) | **Never trust expired `enforcement`**; re-probe, and if no fresh plugin report exists, cap at `L3a` per Rung 2 |
| **4** | `schema` **mismatch** or malformed JSON | **Zero backwards-compat guessing**; degrade to `generic` conservative baseline and prompt to update the writer plugin |
| **5** | **Self-contradictory report** (claims hard gate while hook evidence is `false`, or `enforcement > capability`) | Clamp to **conservative tier** (`L3a` or `capability`) and surface the exact contradiction in `unknowns` |

- **Five Manual Fallback Prompts** (Rung 1 only; unconfirmed items take parenthesized conservative defaults): (1) Which host product/environment is running (`'generic'`)? (2) Is a shell/command tool available (`shell='none'`)? (3) Are native subagent or shared taskboard tools available (`taskboard='none'`)? (4) Is a verified pre-tool-use hard-deny hook active (`intercept='unknown'`)? (5) Is the skills directory writable (`skillctl='readonly'`)?
