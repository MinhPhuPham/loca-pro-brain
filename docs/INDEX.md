# locapb Documentation

## Architecture

| Document | Covers |
|----------|--------|
| [architecture.md](architecture.md) | System overview, 5-layer design, 6 knowledge sources, file structure, schemas, design decisions |
| [graph.md](graph.md) | Layer 1: Code Graph — 10-language parser, 12 edge types (7 structural + 5 side-effect), BFS CTE, risk, communities, docstring extraction |
| [memory.md](memory.md) | Layer 2: Memory — 4-layer stack (graph-expanded L2, RRF L3), Wing/Room/Hall, learning pipeline, doc ingestion, reconciliation |
| [brain.md](brain.md) | Layer 5: Brain Router — analyze() pipeline, intent, sizing, compact format, workflow templates, auto-learning |
| [skills.md](skills.md) | Layer 4: Skills — 9 auto-generated types, GRAPH_REPORT, user skills registry, 195-skill catalog |
| [integration.md](integration.md) | 34 MCP tools, hooks (Claude Code/Codex/Cursor), CLI reference (15 commands), config, LLM providers |

## Quick Reference

```
49 modules, 11,628 lines

locapb/
├── graph/      3,646 lines  Layer 1: Tree-sitter → SQLite (12 edge types, 10 languages, docstrings)
├── memory/     2,609 lines  Layer 2: 4-layer stack, graph-expanded, doc ingestion, reconciliation
├── brain/      1,541 lines  Layer 5: Intent → Size → Graph → Memory → Skills → Assemble
├── core/         844 lines  Foundation: config, workspace, LLM providers (Ollama/LM Studio/OpenRouter)
├── cli.py        844 lines  15 CLI commands
├── server/       590 lines  34 MCP tools
├── skills/       557 lines  Auto-generated ARCHITECTURE, CONVENTIONS, GRAPH_REPORT + 6 more
├── hooks/        394 lines  Claude Code, Codex, Cursor, generic
├── skills_ctrl/  344 lines  User skills: install from GitHub/local, per-language
└── catalog/      253 lines  195 claude-skills indexed
```

## 6 Knowledge Sources

| # | Source | Reads | Stores | Auto? |
|---|--------|-------|--------|-------|
| 1 | Code structure | .py/.ts/.swift/.kt | graph.db nodes + edges | `build` |
| 2 | Docstrings | Triple-quote strings | node.extra {"docstring": ...} | `build` |
| 3 | Project docs | README.md, docs/*.md | memory.db documents | `build` |
| 4 | Conversation | User prompts | memory.db decisions/facts | Every analyze() |
| 5 | Git changes | git diff line ranges | memory.db session docs | `learn` |
| 6 | Commit messages | git log subjects | memory.db history | `build` |

Stale knowledge is auto-invalidated via `reconcile_knowledge()` on every build.

## Legacy

The files `01-overview.md` through `07-validation.md` are the original plan v2 documents.
They are kept for historical reference but are superseded by the documents above.
