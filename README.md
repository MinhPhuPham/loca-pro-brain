# locapb — Local Project Brain

A local-first MCP server that pre-computes code relationships, accumulates project memory, and auto-generates context docs — so AI coding agents finish tasks in **one prompt** instead of five.

```
                         locapb (local, <1ms queries, $0)
                         ┌──────────────────────────────────┐
Your code ──────────────►│  Code Graph    function→caller   │
                         │  Memory        past decisions    │──► ~800 tokens ──► Network LLM ──► done
User prompt ────────────►│  Skills        CONVENTIONS.md    │
                         │  Brain Router  intent→assemble   │
                         └──────────────────────────────────┘
                              ↑                     ↓
                         git diff            memory learns
                         (auto)              (auto)
```

**Without locapb:** LLM reads 50 files, burns 12K+ tokens, needs 5 prompts.
**With locapb:** LLM gets 800 tokens of surgical context, finishes in 1 prompt.

---

## Quick Start

```bash
# Install
pip install -e ".[all]"

# Initialize workspace
cd /your/project
locapb init --stack "Python, FastAPI"

# Build code graph + skills
locapb build

# Connect to Claude Code
locapb hooks install

# Done. locapb_analyze is called automatically before every task.
```

---

## How It Works

### The Lifecycle

```
┌─────────────────────────────────────────────────────────────┐
│  1. BUILD (one-time)                                        │
│     locapb build                                            │
│     Parse code → graph → communities → risk → skills        │
│     Result: 448 nodes, 2504 edges, 41 clusters, 16 docs    │
│                                                             │
│  2. WORK (every prompt — automatic via hooks)               │
│     Agent calls locapb_analyze("fix processPayment")        │
│     → Intent: bug_fix → BFS: 35 affected → Memory: L0+L1   │
│     → Skills: CONVENTIONS + module doc → ~320 tokens        │
│     → Agent fixes in ONE prompt                             │
│                                                             │
│  3. LEARN (after session — automatic via hooks)             │
│     locapb learn                                            │
│     git diff → 17 files → 197 functions → 97 affected       │
│     → local AI writes summary to memory                     │
│     → next session starts with context, zero re-reading     │
│                                                             │
│  4. REPEAT                                                  │
│     Memory gets smarter. Skills regenerate. Tokens drop.    │
└─────────────────────────────────────────────────────────────┘
```

### Performance (measured on locapb's own codebase)

| Operation | Time | Notes |
|-----------|------|-------|
| Full build (55 files) | 0.26s | Parallel parsing, 8 workers |
| analyze() | 0.5ms | Intent → graph → memory → skills → assemble |
| BFS blast radius | 1.6ms | Recursive CTE on SQLite |
| FTS search | 0.1ms | SQLite FTS5 |
| Incremental update | 0.04s | Only changed files |
| Session learning | 0.11s | git diff → graph → memory |

---

## CLI Commands

| Command | Description |
|---------|-------------|
| `locapb init` | Initialize workspace (`--stack`, `--team`) |
| `locapb build` | Full build: parse → resolve → communities → risk → skills |
| `locapb learn` | Learn from code changes: git diff → graph → memory |
| `locapb update` | Incremental graph update (changed files only) |
| `locapb serve` | Start MCP server (stdio) |
| `locapb watch` | Auto-update on file changes |
| `locapb status` | Workspace stats |
| `locapb gain` | Token savings dashboard |
| `locapb hooks install` | Connect to Claude Code |
| `locapb hooks codex` | Connect to Codex |
| `locapb hooks cursor` | Connect to Cursor |
| `locapb hooks show-config` | Print MCP config for any agent |
| `locapb skills sync` | Clone/update claude-skills repo |
| `locapb skills suggest` | Recommend skills for your project |

---

## MCP Tools (30)

Once connected, your AI agent has these tools:

**Primary** — call `locapb_analyze` first, always.

| Tool | What it returns | ~Tokens |
|------|----------------|---------|
| `locapb_analyze` | Full context: graph + memory + skills | 300–2,000 |
| `locapb_plan` | Step-by-step plan for medium/big tasks | 500–1,500 |
| `locapb_execute_step` | Context for one plan step | 400–800 |
| `locapb_suggest` | Quick classification | ~100 |
| `locapb_status` | Workspace health | ~100 |

**Graph** (9) — `graph_search`, `graph_impact`, `graph_risk`, `graph_flows`, `graph_flow_detail`, `graph_community`, `graph_tests`, `graph_architecture`, `graph_diff`

**Memory** (6) — `memory_search`, `memory_decisions`, `memory_facts`, `memory_history`, `memory_patterns`, `memory_entities`

**Learning** (3) — `feedback`, `remember`, `forget`

**Skills** (3) — `skill_read`, `skill_list`, `skill_search`

**Workspace** (4) — `build`, `update`, `snapshot`, `config`

---

## Architecture

See [`docs/`](docs/) for detailed documentation:

| Document | What it covers |
|----------|---------------|
| [Architecture Overview](docs/architecture.md) | 5-layer system, data flow, design decisions |
| [Code Graph](docs/graph.md) | Parser, resolver, BFS, risk, communities, god nodes |
| [Memory](docs/memory.md) | 4-layer stack, Wing/Room/Hall, learning loop, temporal KG |
| [Brain Router](docs/brain.md) | Intent, sizing, skill selection, assembly, workflows |
| [Skills](docs/skills.md) | Auto-generated docs, GRAPH_REPORT, regeneration |
| [Integration](docs/integration.md) | MCP tools, hooks, agent setup, config |

---

## Data Storage

```
~/.locapb/
├── config.toml                    # Global config
├── skills-repo/                   # Cloned claude-skills (locapb skills sync)
├── catalog/claude_skills.json     # Skill index
└── workspaces/<hash>/             # One per project
    ├── graph.db                   # Nodes, edges, flows, communities
    ├── memory.db                  # Decisions, facts, patterns, documents, wiki
    ├── identity.md                # L0: project name, stack, team
    ├── vectors/vectors.db         # FTS5 search index
    ├── skills/                    # Auto-generated docs
    │   ├── ARCHITECTURE.md
    │   ├── CONVENTIONS.md
    │   ├── GRAPH_REPORT.md
    │   ├── RISK-ZONES.md
    │   ├── modules/<cluster>.md
    │   └── plans/<id>.md
    └── config.toml                # Per-workspace overrides
```

No data leaves your machine. Ollama (optional) runs locally.

---

## Install Options

| Extra | What it adds | Command |
|-------|-------------|---------|
| *(core)* | Python/TS/JS parsing, CLI, MCP | `pip install -e .` |
| `[graph]` | Leiden community detection (igraph) | `pip install -e ".[graph]"` |
| `[languages]` | Go + Rust parsers | `pip install -e ".[languages]"` |
| `[vectors]` | ChromaDB semantic search | `pip install -e ".[vectors]"` |
| `[dev]` | pytest, ruff | `pip install -e ".[dev]"` |
| `[all]` | Everything | `pip install -e ".[all]"` |

**Requirements:** Python 3.10+, git

---

## License

MIT
