# §20–24 Delivery

← [05-system-design.md](./05-system-design.md) | Next → [07-validation.md](./07-validation.md)

---

## 20. Token Economics

### Per-prompt comparison

| Scenario | Without locapb | With locapb (small) | With locapb (medium) |
|---|---|---|---|
| Context gathering | 5,000–15,000 tok | 0 (done locally) | 0 (done locally) |
| locapb context | — | 500–1,200 tok | 800–1,500 tok |
| Skills loaded | — | 200–500 tok | 300–600 tok |
| Plan overhead | — | — | 200–400 tok (plan step) |
| LLM reasoning | 2,000–8,000 tok | 800–2,000 tok | 1,000–2,500 tok |
| **Total** | **7,000–23,000** | **1,500–3,700** | **2,300–5,000** |
| **Prompts needed** | **3–8** | **1** | **1 per step** |

### The real savings: fewer prompts

```
WITHOUT locapb (typical medium task):
  Prompt 1: explore codebase        ~10,000 tokens
  Prompt 2: "no, wrong file"         ~8,000 tokens
  Prompt 3: implement (partially)   ~12,000 tokens
  Prompt 4: "you forgot the tests"   ~6,000 tokens
  Prompt 5: fix tests + convention   ~8,000 tokens
  Total: 5 prompts, ~44,000 tokens

WITH locapb (same task):
  locapb_plan: builds 4-step plan    ~0 (local)
  User confirms plan                 ~0
  Step 1: implement core change      ~3,000 tokens
  Step 2: update callers             ~2,500 tokens
  Step 3: add tests                  ~2,000 tokens
  Step 4: verify conventions         ~1,500 tokens
  Total: 4 steps, ~9,000 tokens

  SAVINGS: 80% fewer tokens, 0 wasted prompts
```

---

## 21. Tech Stack

### Core (required)

| Component | Library | Why |
|---|---|---|
| Language | Python 3.10+ | MCP ecosystem, rapid development |
| Code parsing | `tree-sitter` + grammars | Multi-language AST extraction |
| Graph storage | `sqlite3` (stdlib) | Zero-dep, WAL mode, recursive CTE |
| Vector storage | `chromadb` | Local-first, built-in embeddings |
| MCP server | `mcp` SDK or raw JSON-RPC | stdio transport |
| CLI | `click` | Subcommands, help |
| File watching | `watchdog` | Auto-update on file change |
| HTTP client | `httpx` | For LLM provider calls |

### Optional

| Component | Library | Feature |
|---|---|---|
| Leiden clustering | `graspologic` / `igraph` | Better community detection |
| Local embeddings | `sentence-transformers` | Offline semantic search |
| Rich terminal | `rich` | Pretty CLI output |

---

## 22. File Structure

```
locapb/
├── __init__.py
├── __main__.py
├── cli.py                       # Click CLI: init, build, update, serve, hook, gain
│
├── core/
│   ├── config.py                # TOML config loader
│   ├── workspace.py             # Workspace detection + path resolution
│   ├── providers.py             # LLM provider abstraction (Ollama, OpenRouter, LMStudio)
│   ├── tokens.py                # Token estimation + budget
│   └── security.py              # Path validation, sanitization
│
├── graph/                       # Engine 1: Code Graph
│   ├── parser.py                # Tree-sitter → nodes + edges
│   ├── store.py                 # SQLite GraphStore
│   ├── incremental.py           # Build, update, watch
│   ├── risk.py                  # Risk scoring
│   ├── flows.py                 # Execution flow tracing
│   ├── communities.py           # Clustering
│   ├── search.py                # Keyword + vector search
│   └── languages/               # Per-language configs
│       ├── python_lang.py
│       ├── typescript_lang.py
│       ├── go_lang.py
│       └── ...
│
├── memory/                      # Engine 2: Workspace Memory
│   ├── store.py                 # SQLite MemoryStore
│   ├── vectors.py               # ChromaDB wrapper
│   ├── layers.py                # 4-layer stack (L0–L3)
│   ├── extractor.py             # Post-prompt extraction
│   ├── patterns.py              # Success pattern tracking
│   ├── entities.py              # Entity registry
│   └── snapshots.py             # Context snapshots
│
├── skills/                      # Engine 3: Skill Generator ← NEW
│   ├── generator.py             # Main skill generation orchestrator
│   ├── architecture.py          # ARCHITECTURE.md generator
│   ├── conventions.py           # CONVENTIONS.md generator
│   ├── workflows.py             # WORKFLOWS.md generator
│   ├── errors.py                # ERROR-PATTERNS.md generator
│   ├── modules.py               # Per-community module doc generator
│   ├── testmap.py               # TEST-MAP.md generator
│   ├── dependencies.py          # DEPENDENCY-MAP.md generator
│   ├── risks.py                 # RISK-ZONES.md generator
│   ├── entities_doc.py          # entities/*.md generator
│   └── plans.py                 # Plan file management
│
├── brain/                       # Engine 4: Brain Router ← NEW
│   ├── router.py                # Main orchestrator: analyze → size → plan → assemble
│   ├── intent.py                # Intent classification
│   ├── sizer.py                 # Task sizing (small/medium/big)
│   ├── planner.py               # Plan builder (for medium/big tasks)
│   ├── assembler.py             # Context assembly with token budget
│   ├── skill_selector.py        # Select relevant skill files
│   └── post_prompt.py           # Post-prompt learning loop
│
├── server/                      # MCP interface
│   ├── main.py                  # MCP server: register all tools
│   ├── tools_primary.py         # analyze, plan, execute_step, status, suggest
│   ├── tools_graph.py           # graph_search, graph_impact, graph_risk, ...
│   ├── tools_memory.py          # memory_search, memory_decisions, feedback, remember
│   ├── tools_skills.py          # skill_read, skill_list, skill_search ← NEW
│   └── tools_workspace.py       # build, update, snapshot, config
│
├── hooks/                       # AI agent integration
│   ├── claude_code.py
│   ├── codex.py
│   ├── cursor.py
│   ├── copilot.py
│   ├── gemini.py
│   ├── windsurf.py
│   └── generic.py
│
└── tests/
    ├── test_parser.py
    ├── test_graph.py
    ├── test_memory.py
    ├── test_skills.py
    ├── test_brain.py
    ├── test_sizer.py
    ├── test_planner.py
    └── fixtures/
```

---

## 23. Build Phases

```
Phase 1 (2 weeks)        Phase 2 (3 weeks)        Phase 3 (2 weeks)        Phase 4 (2 weeks)
─────────────────        ─────────────────        ─────────────────        ─────────────────
Graph + Basic MCP        Skills + Brain Router    Learning + Planning      Polish + Agents

• SQLite graph store     • Skill generator:       • Post-prompt learning   • Community detection
• Tree-sitter parser       ARCHITECTURE.md          loop                  • Execution flows
  (Python + TS)            CONVENTIONS.md         • Decision extraction    • Risk scoring formula
• Incremental updates      modules/*.md           • Pattern reinforcement  • File watcher (auto)
• Basic MCP server       • Brain Router:          • Temporal fact KG       • 8+ languages
  (5 tools)                intent classifier      • Plan builder (med)     • Hook installers
• Workspace model          task sizer             • Plan execution flow      (all 7 agents)
• CLI: init, build,        context assembler      • WORKFLOWS.md gen       • Error-patterns.md
  serve                    skill selector         • Feedback tools         • Performance tuning
• Memory store (basic)   • LLM provider layer     • Snapshot save/restore  • pip installable
• L0 + L1 memory         • Full MCP tools (30)    • CLI: gain, feedback    • README + docs
• ChromaDB setup         • L2 memory (semantic)   • Plan builder (big)     • ARCHITECTURE.md
                         • OpenRouter integration • TEST-MAP.md gen          (for locapb itself)
```

---

## 24. Phase Specs

### Phase 1 (Weeks 1–2): Foundation

**Goal:** Working code graph + basic MCP that Claude Code can query.

**Week 1:**
- [ ] `core/workspace.py` — repo detection, workspace creation
- [ ] `core/config.py` — TOML config with defaults
- [ ] `graph/store.py` — SQLite schema, upsert, BFS recursive CTE
- [ ] `graph/parser.py` — Tree-sitter: Python + TypeScript
- [ ] `graph/incremental.py` — `full_build()` with SHA-256 skip
- [ ] `graph/search.py` — keyword search on nodes

**Week 2:**
- [ ] `memory/store.py` — SQLite schema for prompts, decisions, facts
- [ ] `memory/layers.py` — L0 (identity.md) + L1 (active decisions)
- [ ] `memory/vectors.py` — ChromaDB setup, basic add/search
- [ ] `server/main.py` — MCP stdio server, 5 tools: `analyze`, `status`, `graph_search`, `graph_impact`, `memory_decisions`
- [ ] `cli.py` — `init`, `build`, `serve`
- [ ] `hooks/claude_code.py` — auto-install MCP config
- [ ] Tests for parser, graph store, memory store

**Deliverable:** `locapb init && locapb build && locapb serve` → Claude Code can call `locapb_analyze("fix function X")` and get graph context back.

---

### Phase 2 (Weeks 3–5): Skills + Brain Router

**Goal:** Skill files auto-generated. Brain Router assembles full context. One-prompt completion for small tasks.

**Week 3:**
- [ ] `skills/generator.py` — orchestrator: triggers, file management
- [ ] `skills/architecture.py` — generate ARCHITECTURE.md from communities
- [ ] `skills/conventions.py` — extract conventions from code patterns
- [ ] `skills/modules.py` — per-community module docs
- [ ] `skills/dependencies.py` — DEPENDENCY-MAP.md from graph edges
- [ ] `skills/risks.py` — RISK-ZONES.md from risk scores

**Week 4:**
- [ ] `brain/intent.py` — rule-based + graph-enhanced intent classifier
- [ ] `brain/sizer.py` — task sizing algorithm (small/medium/big)
- [ ] `brain/skill_selector.py` — pick relevant skills for prompt
- [ ] `brain/assembler.py` — token-budgeted context assembly
- [ ] `brain/router.py` — full `analyze()` pipeline

**Week 5:**
- [ ] `core/providers.py` — Ollama, LM Studio, OpenRouter providers
- [ ] All 30 MCP tools wired up
- [ ] `server/tools_skills.py` — skill_read, skill_list, skill_search
- [ ] L2 memory (semantic search on intent)
- [ ] Integration test: full analyze pipeline → verify payload quality

**Deliverable:** `locapb_analyze("add null check to processPayment")` returns: graph context + module doc + conventions + relevant history + suggested approach. Network LLM completes in one prompt.

---

### Phase 3 (Weeks 6–7): Learning + Planning

**Goal:** locapb gets smarter after every prompt. Medium/big tasks get plans.

**Week 6:**
- [ ] `brain/post_prompt.py` — learning loop: log, extract, reinforce
- [ ] `memory/extractor.py` — decision/entity/fact/outcome extractors
- [ ] `memory/patterns.py` — pattern creation + reinforcement + decay
- [ ] `memory/entities.py` — entity upsert with temporal tracking
- [ ] Temporal facts: `valid_from`/`valid_to`, invalidation
- [ ] `skills/workflows.py` — WORKFLOWS.md from success patterns
- [ ] Memory-driven skill regeneration trigger

**Week 7:**
- [ ] `brain/planner.py` — plan builder using graph + memory + local LLM
- [ ] `skills/plans.py` — plan save/load/archive
- [ ] `server/tools_primary.py` — `locapb_plan`, `locapb_execute_step`
- [ ] `locapb_feedback`, `locapb_remember`, `locapb_forget` tools
- [ ] `memory/snapshots.py` — save/restore named snapshots
- [ ] CLI: `locapb gain` (token savings dashboard)
- [ ] Integration test: 10-prompt sequence → verify memory accumulation

**Deliverable:** After 10 prompts, `locapb_analyze` returns richer context. Medium tasks get auto-generated plans. `locapb gain` shows token savings.

---

### Phase 4 (Weeks 8–9): Polish + All Agents

**Goal:** Production-ready. Works with 7 AI agents. 10+ languages.

**Week 8:**
- [ ] `graph/communities.py` — Leiden → Louvain → file-based
- [ ] `graph/flows.py` — entry-point detection, flow tracing, criticality
- [ ] `graph/risk.py` — full 5-factor risk formula
- [ ] `graph/languages/` — Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin
- [ ] `graph/incremental.py` — `watch()` with watchdog + debounce
- [ ] `skills/errors.py` — ERROR-PATTERNS.md generator
- [ ] `skills/testmap.py` — TEST-MAP.md generator

**Week 9:**
- [ ] `hooks/` — all 7 agents: Claude Code, Codex, Cursor, Copilot, Gemini, Windsurf, Cline
- [ ] Performance: profile SQLite queries, optimize large repos (5K+ files)
- [ ] `pyproject.toml` — pip installable with extras: `pip install locapb[all]`
- [ ] README.md — installation, quickstart, config, examples
- [ ] ARCHITECTURE.md — full architecture doc for locapb itself
- [ ] Benchmark: measure actual token savings on 3 real repos

**Deliverable:** `pip install locapb && cd my-repo && locapb init && locapb build` → works with Claude Code, Codex, Cursor out of the box. Measurable 70%+ token savings.
