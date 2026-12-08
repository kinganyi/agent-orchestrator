<div align="center">
  <img src="./assets/logo.svg" alt="agent-orchestrator logo" width="108" height="108" />

  <h1>agent-orchestrator</h1>

  <p><strong>Turn multi-agent coding from "hoping models behave" into deterministic engineering discipline.</strong></p>

  <p>
    <strong>English</strong> | <a href="./README.zh-CN.md">简体中文</a>
  </p>

  <p>
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-3B82F6.svg?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Agent_Skills_Standard-AAIF-06B6D4.svg?style=flat-square" alt="Agent Skills Standard (AAIF)" />
    <img src="https://img.shields.io/badge/Dependencies-Zero_(Stdlib_Only)-10B981.svg?style=flat-square" alt="Zero Dependencies" />
    <img src="https://img.shields.io/badge/Cross--Host-Claude_Code_%7C_Codex_%7C_Cursor_%7C_DSH-6366F1.svg?style=flat-square" alt="Cross-Host Compatible" />
  </p>
</div>

<div align="center">
  <h3>🎬 v0.1 Promo Film (Generated End-to-End with MOGA)</h3>
  <a href="https://raw.githubusercontent.com/kinganyi/agent-orchestrator/main/assets/promo-v0.1.mp4">
    <img src="./assets/promo-v0.1-poster.png" alt="agent-orchestrator v0.1 Promo Film — Click to Watch" width="840" />
  </a>
  <p>
    <sub>
      ▶ <strong><a href="https://raw.githubusercontent.com/kinganyi/agent-orchestrator/main/assets/promo-v0.1.mp4">Stream 1080p MP4 w/ Original Stereo Score (40s · 5.8 MB)</a></strong> · <a href="./assets/promo-v0.1.mp4">View in Repository</a><br/>
      Crafted end-to-end (continuous 3D optical space, 5-act kinetic typography &amp; frame-synced ambient score) with <a href="https://trymoga.app"><strong>MOGA (<code>trymoga.app</code>)</strong></a>.<br/>
      Special thanks to the official repository <a href="https://github.com/HumanHarness/MOGA"><strong>HumanHarness/MOGA</strong></a> — <em>"Human taste, turned into lint — motion graphics studio built for AI agents."</em>
    </sub>
  </p>
</div>

---

## Why Multi-Agent Setups Break in Production

Spawning parallel coding agents is easy. Getting clean, mergeable code back without collateral damage is where most workflows collapse:

- **Silent file clobbering**: Two subagents edit `src/types.ts`, `router.ts`, or `package.json` simultaneously; the slower writer silently overwrites the faster one.
- **Phantom "hard locks"**: Prompts say *"do not touch files outside your module"*, assuming the runtime enforces it—when no pre-tool hook is actually wired.
- **Branch hijacking across windows**: A parallel session runs `git checkout` or `git add -A` in a shared working tree, landing commits on the wrong branch or wiping sibling work via `git reset --hard`.
- **Zombie delegations & fake settlements**: Background subagents time out or crash without closing their ledger state, deadlocking concurrency slots—or worse, an agent manually fabricates a `"done"` row to clear the queue.
- **False-green verification**: Subagents report `"all tests passed"` when the test runner actually skipped 100% of cases (`SKIP` treated as `PASS`) or asserted against stale mocks.

**`agent-orchestrator`** fixes these failure modes at the protocol and tooling layer. Instead of bloated persona roleplay, it gives your lead agent **4-tier risk routing**, **host capability probing (`L0`–`L3b`)**, **Phase 0/1/2 shared-hub extraction**, **orthogonal write-scope contracts**, and **6 zero-dependency local verification scripts**.

---

## One-Line Install

### Option 1: Vercel `skills` CLI ( Claude Code, Codex, Cursor, OpenCode & 50+ hosts )

```bash
# English edition (recommended for global / English workflows)
npx skills add kinganyi/agent-orchestrator --skill agent-orchestrator

# Chinese native edition (简体中文原生版)
npx skills add kinganyi/agent-orchestrator --skill agent-orchestrator-zh

# Or interactive picker (choose either or both)
npx skills add kinganyi/agent-orchestrator
```

### Option 2: Cursor Plugin / Team Marketplace

This repository ships native `.cursor-plugin/plugin.json` and `.cursor-plugin/marketplace.json` manifests at the root.
- **Team / Personal Marketplace**: Import `https://github.com/kinganyi/agent-orchestrator` in Cursor Settings → Plugins / Marketplaces.
- **Local Plugin**: Clone directly into Cursor's local plugin directory (copy/clone rather than symlink):
  ```bash
  git clone https://github.com/kinganyi/agent-orchestrator.git ~/.cursor/plugins/local/agent-orchestrator
  ```

### Option 3: Manual Git Clone / Copy ( Path Cheat Sheet )

Clone the repository once and copy the track you want (`skills/agent-orchestrator` or `skills/agent-orchestrator-zh`) into your agent's skill directory:

```bash
git clone https://github.com/kinganyi/agent-orchestrator.git
```

| Host / Harness | Global Skills Directory | Project-Scoped Skills Directory |
| :--- | :--- | :--- |
| **Claude Code** | `~/.claude/skills/` | `.claude/skills/` |
| **OpenAI Codex CLI** | `~/.codex/skills/` or `~/.agents/skills/` | `.agents/skills/` |
| **Cursor** | `~/.cursor/skills/` | `.cursor/skills/` |
| **WorkBuddy** | `~/.workbuddy/skills/` | `.codebuddy/skills/` |
| **DeepSeek Harness (DSH)** | `~/.dsh/skills/` | `.dsh/skills/` |

---

## Architecture & Execution Model

### 1. Four-Tier Risk Routing

`agent-orchestrator` never pays heavy coordination tax on simple tasks. Every request is routed by write-concurrency risk first:

```mermaid
flowchart TD
    Req["Incoming Engineering Task"] --> T0{"<= 2 tightly coupled files<br/>or no clear acceptance command?"}
    T0 -->|Yes| Solo["Tier 0: Solo Execution<br/>Exit orchestration · 0 subagents · zero overhead"]
    T0 -->|No| T1{"Zero disk writes?<br/>(Audit / Search / Blind Review)"}
    T1 -->|Yes| Light["Tier 1: Read-Only Fan-Out<br/>Skip host probe · parallel subagents · yield turn immediately"]
    T1 -->|No| T2{"Single active writer at a time?<br/>(PRD -> Arch -> Code -> QA)"}
    T2 -->|Yes| Med["Tier 2: Sequential Relay<br/>Pass full upstream artifacts (no summaries) · blind review gate"]
    T2 -->|No| Heavy["Tier 3: Concurrent Multi-Writer / Multi-Window<br/>1. Run probe_host (verify L0-L3b effective tier)<br/>2. Phase 0/1/2 shared-hub extraction<br/>3. Disjoint write_scopes or pre-allocated Git Worktrees<br/>4. Verify with scope_check & ledger_check"]
```

### 2. Phase 0 / 1 / 2 Shared-Hub Two-Stage Extraction

Never assign shared central files (`index.ts`, `types.ts`, `router.ts`, `package.json`) to parallel writers:

```text
  [Phase 0 · Lead Single-Point Freeze]
  Lead writes shared type definitions, interface stubs, and dependencies to disk first.
                 │
                 ▼
  [Phase 1 · Orthogonal Parallel Execution]
  ┌──────────────────────────────────────┐   ┌──────────────────────────────────────┐
  │ Subagent A                           │   │ Subagent B                           │
  │ write_scopes: ["src/billing/**"]     │   │ write_scopes: ["src/audit/**"]       │
  │ Shared hubs: READ-ONLY (Hands Off!)  │   │ Shared hubs: READ-ONLY (Hands Off!)  │
  │ Returns <=15-line anti-compaction    │   │ Returns <=15-line anti-compaction    │
  │ receipt + exact EXIT code            │   │ receipt + exact EXIT code            │
  └──────────────────┬───────────────────┘   └──────────────────┬───────────────────┘
                     └───────────────────┬──────────────────────┘
                                         ▼
  [Phase 2 · Lead Centralized Wiring & Verification]
  Lead wires exports/routes in shared hubs, runs scope_check.py, and re-runs full integration tests.
```

---

## Quick Start Prompts

### Prompt A: Initialize Workspace Multi-Agent Governance ( Multi-Window / Team Lead )

> Load `agent-orchestrator`. Probe our current host environment (`probe_host.py --human`) and report our `capability / enforcement / effective` tier in 3 lines. We are opening parallel sessions on this repo—set up a lightweight task board with disjoint `write_scopes`, verify session identity before touching shared docs, and enforce the Git 4-guardrail commit checklist.

### Prompt B: Daily Parallel Feature Dispatch ( Phase 0/1/2 + Blind Review )

> Use `agent-orchestrator` to implement the Billing Export module and the Audit Webhook module in parallel:
> 1. Run **Phase 0** yourself to freeze shared interfaces in `src/types.ts`.
> 2. Dispatch two parallel subagents (**Phase 1**) locked to `src/billing` and `src/audit` with self-contained dispatch cards and `<=15`-line receipts.
> 3. Wire routes in **Phase 2**, run `scope_check.py`, and spawn a zero-bias blind reviewer subagent given only the artifact paths and acceptance criteria.

*(For Chinese prompts, load `agent-orchestrator-zh` and use natural Chinese instructions—see [README.zh-CN.md](./README.zh-CN.md).)*

---

## Zero-Dependency Deterministic Verification Toolchain

Bundled identically under `skills/agent-orchestrator/scripts/` and `skills/agent-orchestrator-zh/scripts/`.

> **Security & Trust Guarantee**:
> - **100% Standard Library Only** (Python 3.8+ / Windows PowerShell 5.1+) — zero `pip` or `npm` runtime dependencies.
> - **Zero Network Calls** — no telemetry, no remote fetches, 100% offline local execution.
> - **Safe Execution** — zero `shell=True`, zero `eval`/`exec`, read-only probing by default, and built-in `--selftest` mutation suites.

| Script | Responsibility | Example Invocation & Exit Codes |
| :--- | :--- | :--- |
| **`probe_host.py`** | 5-dimension host capability probe (`D1`–`D5`), 4-level active-session priority chain, Electron `app.asar` version reader, and `collab-ops/boundary@1` merger (`L0`–`L3b`). | `python -B scripts/probe_host.py --human`<br/>Exit `0` ok · `1` usage/protected path · `3` unreadable |
| **`probe_host.ps1`** | Byte-isomorphic Windows PowerShell native probe for environments without Python (UTF-8 with BOM). | `powershell -NoProfile -File scripts/probe_host.ps1 -Human`<br/>Exit `0` / `1` / `3` |
| **`scope_check.py`** | Pre-commit & pre-tool write-scope verifier: component-wise path coverage, 4 finding classes (`unresolvable`, `out-of-workspace`, `out-of-scope`, `overlap`), `runId` ledger settlement deduction, and Windows Junction `realpath` rescue. | `python -B scripts/scope_check.py --owner dev-a --scope src/billing --target src/billing/api.ts`<br/>`python -B scripts/scope_check.py --selftest` |
| **`ledger_check.py`** | Delegation ledger (`ledger.jsonl` v2 / v1) health auditor: catches zombie delegations beyond heartbeat TTL, duplicate/orphan settlements, and forbidden manual fake settlements. | `python -B scripts/ledger_check.py --ttl-minutes 30`<br/>`python -B scripts/ledger_check.py --selftest` |
| **`session_id_probe.py`** | Multi-window session identity verifier (`CODEBUDDY_SESSION_ID`, `DSH_SESSION_ID`, `CLAUDE_SESSION_ID`, etc.) with strict prefix matching and ambiguity circuit-breaking against a markdown session registry. | `python -B scripts/session_id_probe.py --registry docs/sessions.md --human`<br/>`python -B scripts/session_id_probe.py --selftest` |
| **`doc_lifecycle_check.py`** | Anti-doc-proliferation linter enforcing **State Projections vs. Historical Events** (`<=15` root projections, no `-v2`/`-final`/`-YYYYMMDD` suffixes outside `archive/`, valid `as-of` ISO timestamps with timezone math). | `python -B scripts/doc_lifecycle_check.py --docs ./docs`<br/>`python -B scripts/doc_lifecycle_check.py --selftest` |

---

## Repository Layout

```text
agent-orchestrator/
├── .cursor-plugin/
│   ├── plugin.json               # Cursor Plugin manifest
│   └── marketplace.json          # Cursor Marketplace catalog (Developer Tools / Productivity)
├── assets/
│   ├── logo.svg                  # 512x512 vector icon
│   ├── promo-v0.1-poster.png     # 1080p optical poster preview (<360 KB)
│   └── promo-v0.1.mp4            # v0.1 40s 1080p promo film w/ stereo score (MOGA)
├── skills/
│   ├── agent-orchestrator/       # English international edition (name: agent-orchestrator)
│   │   ├── SKILL.md              # L1 zero-hop hot path (<100 lines)
│   │   ├── references/           # 10 single-hop deep contracts & host adapters
│   │   └── scripts/              # 6 zero-dependency verification scripts
│   └── agent-orchestrator-zh/    # Chinese native edition (name: agent-orchestrator-zh)
│       ├── SKILL.md              # L1 零跳热路径
│       ├── references/           # 10 篇单跳深层契约与跨宿主实战适配器
│       └── scripts/              # 6 个零依赖确定性检查脚本
├── .gitattributes                # Enforces LF line endings across platforms
├── .gitignore
├── LICENSE                       # MIT License
├── README.md                     # English documentation
└── README.zh-CN.md               # Chinese documentation
```

---

## License

Released under the [MIT License](./LICENSE). Copyright (c) 2026 [kinganyi](https://github.com/kinganyi).
