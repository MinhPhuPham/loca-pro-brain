# locapb — Local Project Brain

A local-first MCP server that learns your codebase — code, docs, history — and delivers precise context so AI agents finish in **one prompt**.

```
                    locapb (local, <10ms, $0)
                    ┌───────────────────────────────────┐
  Your code ───────►│ Code Graph   function → caller    │
  Your docs ───────►│ Memory       decisions, history   │──► ~800 tokens ──► LLM ──► done
  Git history ─────►│ Business     what each module does│
  Conversation ────►│ Skills       CONVENTIONS, rules   │
                    │ Brain Router intent → assemble    │
                    └───────────────────────────────────┘
                         ↑                    ↓
                    git diff           memory learns
                    (auto)             (auto)
```

**Without locapb:** LLM reads 50 files, burns 12K+ tokens, needs 5 prompts.
**With locapb:** LLM gets 800 tokens of surgical context, finishes in 1 prompt.

---

## Quick Start

```bash
pip install -e ".[all]"
cd /your/project
locapb init --stack "Python, FastAPI"
locapb build          # graph + docs + skills + knowledge
locapb hooks install   # connect to Claude Code
```

Done. `locapb_analyze` is called automatically before every task.

---

## 6 Knowledge Sources

locapb learns from **everything** in your project, not just code:

| Source | What it reads | What it learns | When |
|--------|-------------|---------------|------|
| **Code** | Every .py/.ts/.swift/.kt file | Functions, calls, inheritance, side-effects | `locapb build` |
| **Docstrings** | Triple-quote strings in functions | What each function DOES ("Process a Stripe charge") | `locapb build` |
| **Project docs** | README.md, docs/*.md | Business purpose, API contracts, architecture | `locapb build` |
| **Conversation** | User prompts | Decisions, entities, facts | Every `analyze()` |
| **Git changes** | `git diff` line ranges | What changed, blast radius, AI summary | `locapb learn` |
| **Commit messages** | `git log` subjects | Why changes were made | `locapb build` |

When code changes, old knowledge is **automatically invalidated** — renamed functions get their stale facts cleaned, updated docs get re-ingested.

---

## How It Works

```
1. BUILD (one-time)
   locapb build
   Parse 64 files → 498 nodes → 3,050 edges → 32 communities
   Extract 226 docstrings → Ingest 172 doc sections → Name communities
   Generate: CONVENTIONS, ARCHITECTURE, RISK-ZONES, GRAPH_REPORT + graph.html

2. WORK (every prompt — automatic via hooks)
   locapb_analyze("fix the resolver scoring")
   → Intent: bug_fix → Graph: 11 affected, callers + callees
   → Docstring: "Score a candidate match by context"
   → Memory: past decisions + doc context → Skills: CONVENTIONS
   → 875 tokens assembled → LLM fixes in ONE prompt

3. LEARN (after session — automatic via hooks)
   locapb learn
   → git diff → line 42-45 changed → processPayment affected
   → Old knowledge about renamed functions invalidated
   → Summary stored → next session starts with context
```

---

## CLI Commands

| Command | What it does |
|---------|-------------|
| `locapb init` | Initialize workspace |
| `locapb build` | Full build: parse → resolve → communities → risk → skills → docs → knowledge |
| `locapb learn` | Learn from git changes + docs |
| `locapb graph --open` | Interactive HTML graph in browser |
| `locapb serve` | Start MCP server (34 tools) |
| `locapb status` | Workspace stats |
| `locapb gain` | Token savings dashboard |
| `locapb watch` | Auto-update on file changes |
| `locapb hooks install` | Connect to Claude Code |
| `locapb hooks codex` | Connect to Codex |
| `locapb hooks cursor` | Connect to Cursor |
| `locapb skills install <source>` | Install skill from GitHub/local |
| `locapb skills list` | List installed skills |
| `locapb skills suggest` | Recommend skills for your project |

---

## Architecture

See [docs/](docs/INDEX.md) for detailed documentation:

| Document | Covers |
|----------|--------|
| [architecture.md](docs/architecture.md) | System overview, 5 layers, data flow, schemas, design decisions |
| [graph.md](docs/graph.md) | Code Graph — 10-language parser, 12 edge types, BFS, risk, communities |
| [memory.md](docs/memory.md) | Memory — 4-layer stack, graph-expanded search, learning pipeline |
| [brain.md](docs/brain.md) | Brain Router — intent, sizing, assembly, workflows, auto-learning |
| [skills.md](docs/skills.md) | Skills — auto-generated docs, user skills, catalog |
| [integration.md](docs/integration.md) | 34 MCP tools, hooks, CLI reference, config |

---

## Performance

| Operation | Time |
|-----------|------|
| Full build (64 files) | 0.9s |
| analyze() | 5.8ms |
| BFS blast radius | 2.7ms |
| FTS search | 0.1ms |
| Memory gather | 0.2ms |

## Install

| Extra | What it adds | Command |
|-------|-------------|---------|
| *(core)* | Python/TS/JS parsing, CLI, MCP | `pip install -e .` |
| `[graph]` | Leiden clustering (igraph) | `pip install -e ".[graph]"` |
| `[languages]` | Go + Rust parsers | `pip install -e ".[languages]"` |
| `[vectors]` | ChromaDB semantic search | `pip install -e ".[vectors]"` |
| `[all]` | Everything | `pip install -e ".[all]"` |

**Requirements:** Python 3.10+, git

---

## License

MIT
