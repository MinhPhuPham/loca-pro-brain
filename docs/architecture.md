# Architecture Overview

## System Design

locapb is a local-first MCP server with 5 layers:

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 5: Brain Router                                          │
│  Intent → Size → Graph Context → Memory → Skills → Assemble    │
│  Single entry point: analyze()  Target: <1ms warm               │
├────────────┬────────────┬────────────┬──────────────────────────┤
│ Layer 1    │ Layer 2    │ Layer 3    │ Layer 4                  │
│ Code Graph │ Memory     │ Session    │ Skill Generator          │
│            │ Palace     │ Wiki       │                          │
│ graph.db   │ memory.db  │ (planned)  │ skills/*.md              │
│ SQLite WAL │ SQLite WAL │            │ auto-generated           │
└────────────┴────────────┴────────────┴──────────────────────────┘
```

## Data Flow

```
User prompt
    │
    ▼
Brain Router ─── classify_intent() ──── "bug_fix, processPayment"
    │
    ├── Graph:  BFS blast radius (35 affected, 1.6ms)
    ├── Memory: L0 identity + L1 decisions + L2 recall (0.2ms)
    ├── Skills: CONVENTIONS.md + module doc (token-budgeted)
    │
    ▼
Assembled context (~320 tokens) ──► Network LLM ──► correct fix
    │
    ▼
Post-prompt learning ──► extract decisions/facts ──► memory.db
```

## Layer Summary

### Layer 1: Code Graph (`locapb/graph/`)

**10 files, 3,154 lines**

Parses source code with Tree-sitter, builds a SQLite graph of function relationships.

| Component | File | What it does |
|-----------|------|-------------|
| Store | `store.py` (550) | SQLite schema, upsert, BFS recursive CTE, FTS5 |
| Parser | `parser.py` (745) | Tree-sitter AST → nodes + edges |
| Resolver | `resolver.py` (277) | Cross-file call resolution (0% → 60% linked) |
| Incremental | `incremental.py` (365) | Parallel parsing, SHA-256 skip, watch mode |
| Risk | `risk.py` (131) | 5-factor scoring: callers, tests, security, flows, crossing |
| Communities | `communities.py` (266) | Leiden clustering + oversized split + file-based fallback |
| Flows | `flows.py` (178) | Entry-point detection, flow tracing, criticality |
| God Nodes | `god_nodes.py` (42) | Top-N most-connected entities |
| Languages | `languages/*.py` | Python, TypeScript/JS, Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin |

### Layer 2: Memory Palace (`locapb/memory/`)

**6 files, 2,286 lines**

Persistent memory with hierarchical metadata. Learns from every session.

| Component | File | What it does |
|-----------|------|-------------|
| Store | `store.py` (1,023) | Documents, decisions, facts, patterns, wiki pages, plans |
| Layers | `layers.py` (221) | 4-layer stack: L0 identity → L1 decisions → L2 recall → L3 deep |
| Hierarchy | `hierarchy.py` (187) | Wing/Room/Hall assignment, importance scoring, freshness, dedup |
| Learning | `learning.py` (334) | Session learning: git diff → graph → AI summary → memory |
| Extractor | `extractor.py` (308) | Rule-based: 9 decision signals, 5 entity patterns, outcome detection |
| Vectors | `vectors.py` (213) | FTS5 default, ChromaDB optional |

### Layer 4: Skill Generator (`locapb/skills/`)

**2 files, 557 lines**

Auto-generates LLM-optimized markdown from graph + memory.

| File | Max tokens | Source |
|------|-----------|--------|
| `ARCHITECTURE.md` | 800 | Graph communities + god nodes |
| `CONVENTIONS.md` | 300 | Memory decisions + code patterns |
| `GRAPH_REPORT.md` | 1,000 | Full audit: stats, risks, gaps, confidence |
| `RISK-ZONES.md` | 200 | Top-10 nodes by risk score |
| `DEPENDENCY-MAP.md` | 300 | Cross-community edges |
| `TEST-MAP.md` | 200 | TESTED_BY edge gaps |
| `WORKFLOWS.md` | 400 | Success patterns by task type |
| `ERROR-PATTERNS.md` | 200 | Failure history |
| `modules/<cluster>.md` | 400 each | Per-community deep dive |

### Layer 5: Brain Router (`locapb/brain/`)

**8 files, 1,464 lines**

Orchestrates all layers. Single entry point: `analyze()`.

| Component | File | What it does |
|-----------|------|-------------|
| Router | `router.py` (174) | 6-step pipeline + workflow templates |
| Intent | `intent.py` (167) | Rule-based: 8 task types, 6 actions, 4 scopes |
| Sizer | `sizer.py` (74) | small (≤2) / medium (3-5) / big (6+) |
| Assembler | `assembler.py` (174) | Token-budgeted assembly (2,000 cap) |
| Skill Selector | `skill_selector.py` (102) | Context-scoped skill loading |
| Planner | `planner.py` (212) | Graph-based step-by-step plans |
| Post-prompt | `post_prompt.py` (186) | Auto-extraction of decisions/facts |
| Skill Suggester | `skill_suggester.py` (375) | Match repo → 195 claude-skills |

## File Structure

**47 modules, 10,109 lines**

```
locapb/
├── cli.py                          # 633  CLI: init, build, learn, update, serve, watch, status, gain, hooks, skills
├── __main__.py                     #   6  python -m locapb entry point
│
├── core/                           #         Foundation
│   ├── config.py                   # 157  TOML config loader (global + workspace, deep-merge)
│   ├── workspace.py                # 159  Git root detection, workspace hash, directory management
│   ├── providers.py                # 460  LLM: Ollama → LM Studio → OpenRouter → Direct API → None
│   ├── tokens.py                   #  22  Token estimation (char/4) + truncation
│   └── security.py                 #  22  Path traversal prevention
│
├── graph/                          #         Layer 1: Code Graph
│   ├── store.py                    # 550  SQLite graph: nodes, edges, BFS recursive CTE, FTS5
│   ├── parser.py                   # 745  Tree-sitter AST → nodes + edges (Python, TS, Go, Rust...)
│   ├── resolver.py                 # 277  Cross-file call resolution (0% → 60% linked)
│   ├── incremental.py              # 365  Parallel build (8 workers), SHA-256 skip, watch mode
│   ├── risk.py                     # 131  5-factor risk scoring (callers, tests, security, flows, crossing)
│   ├── communities.py              # 266  Leiden clustering + oversized split + file-based fallback
│   ├── flows.py                    # 178  Entry-point detection, call chain tracing, criticality
│   ├── god_nodes.py                #  42  Top-N most-connected entities (excludes File/CONTAINS)
│   └── languages/                  #         Tree-sitter language configs
│       ├── python_lang.py          #  63  Python: function_definition, class_definition, imports
│       ├── typescript_lang.py      #  68  TypeScript/JavaScript: function, class, arrow functions
│       ├── go_lang.py              #  54  Go: function_declaration, type_declaration, imports
│       ├── rust_lang.py            #  57  Rust: function_item, struct/enum/trait/impl, use
│       ├── java_lang.py            #  57  Java: method_declaration, class_declaration
│       ├── csharp_lang.py          #  64  C#: method_declaration, class_declaration
│       ├── ruby_lang.py            #  56  Ruby: method, class, module
│       ├── php_lang.py             #  75  PHP: function_definition, class_declaration
│       ├── swift_lang.py           #  57  Swift: function_declaration, class_declaration
│       └── kotlin_lang.py          #  49  Kotlin: function_declaration, class_declaration
│
├── memory/                         #         Layer 2: Memory Palace
│   ├── store.py                    #1023  SQLite: documents, decisions, facts, patterns, wiki, plans
│   ├── layers.py                   # 221  4-layer stack (L0-L3) + Memory Protocol in wake-up
│   ├── hierarchy.py                # 187  Wing/Room/Hall assignment, importance scoring, freshness
│   ├── learning.py                 # 334  Session learning: git diff → graph map → AI summary → memory
│   ├── extractor.py                # 308  Rule-based: 9 decision signals, 5 entity patterns, outcomes
│   └── vectors.py                  # 213  VectorBackend protocol: FTS5 default, ChromaDB optional
│
├── skills/                         #         Layer 4: Skill Generator
│   ├── generator.py                # 454  Orchestrator: generates ARCHITECTURE, CONVENTIONS, modules...
│   └── report.py                   # 103  GRAPH_REPORT.md: stats, god nodes, risks, confidence, gaps
│
├── brain/                          #         Layer 5: Brain Router
│   ├── router.py                   # 174  analyze() pipeline: intent → size → graph → memory → skills
│   ├── intent.py                   # 167  Rule-based: 8 task types, 6 actions, 4 scopes
│   ├── sizer.py                    #  74  Score 5 factors → small (≤2) / medium (3-5) / big (6+)
│   ├── assembler.py                # 174  Token-budgeted assembly (2,000 cap, priority ordering)
│   ├── skill_selector.py           # 102  Load only relevant skills per intent scope
│   ├── planner.py                  # 212  Graph-based step-by-step plans for medium/big tasks
│   ├── post_prompt.py              # 186  Auto-extract decisions/facts after every analyze()
│   └── skill_suggester.py          # 375  Match repo profile → 195 claude-skills (keyword + LLM)
│
├── server/                         #         MCP Interface
│   └── main.py                     # 542  MCP stdio server: 30 tools registered + dispatched
│
├── hooks/                          #         Agent Integration
│   ├── claude_code.py              # 212  Claude Code: PreToolUse/PostToolUse/Stop + hook script
│   ├── codex.py                    #  75  Codex: .codex/config.toml + AGENTS.md
│   ├── cursor.py                   #  68  Cursor: .cursor/mcp.json + .cursorrules
│   └── generic.py                  #  39  Print MCP config JSON for any agent
│
└── catalog/                        #         Skills Catalog
    └── fetcher.py                  # 253  Clone/sync claude-skills repo, index SKILL.md frontmatter
```

### Data directory

```
~/.locapb/
├── config.toml                     # Global config (TOML, deep-merged with defaults)
├── skills-repo/                    # Cloned claude-skills repo (locapb skills sync)
├── catalog/
│   └── claude_skills.json          # Indexed skill catalog (195 skills)
└── workspaces/
    └── <sha256-first-16>/          # One per project (hash of repo path)
        ├── graph.db                # SQLite WAL: nodes, edges, flows, communities
        ├── memory.db               # SQLite WAL: documents, decisions, facts, patterns, wiki
        ├── identity.md             # L0: project name, stack, team
        ├── config.toml             # Per-workspace config overrides
        ├── vectors/
        │   └── vectors.db          # FTS5 search index (or ChromaDB)
        ├── skills/                 # Auto-generated LLM docs
        │   ├── ARCHITECTURE.md     # Community map, god nodes, decisions (800t)
        │   ├── CONVENTIONS.md      # Naming, imports, test coverage (300t)
        │   ├── GRAPH_REPORT.md     # Full audit trail (1000t)
        │   ├── RISK-ZONES.md       # High-risk nodes + untested (200t)
        │   ├── DEPENDENCY-MAP.md   # Import relationships (300t)
        │   ├── TEST-MAP.md         # Test→target mappings (200t)
        │   ├── WORKFLOWS.md        # Success patterns by task type (400t)
        │   ├── ERROR-PATTERNS.md   # Failure history (200t)
        │   ├── modules/            # Per-community deep dive (400t each)
        │   └── plans/              # Saved execution plans
        └── cache/                  # SHA-256 parse cache
```

## Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Database | SQLite WAL | Zero-dep, portable, recursive CTE for graph BFS |
| Parsing | Tree-sitter | Multi-language AST, accurate, fast |
| Search | FTS5 default | Zero-dep; ChromaDB optional for semantic |
| LLM | Ollama → OpenRouter → None | Free local-first, rule-based works without LLM |
| Memory hierarchy | Wing/Room/Hall | +34pp recall (MemPalace benchmark) |
| Edge confidence | EXTRACTED/INFERRED/AMBIGUOUS | Separate certain vs uncertain relationships |
| Parallel parsing | ProcessPoolExecutor 8 workers | 3-5x speedup on large repos |
| Memory pruning | Top-10 × top-5 cap + 30-day expiry | Prevents unbounded fact growth |

## Database Schemas

### graph.db

```
nodes:        id, qualified_name, kind, name, file_path, line_start, line_end,
              file_hash, params, return_type, modifiers, community_id, risk_score,
              confidence (EXTRACTED|INFERRED|AMBIGUOUS), extra

edges:        id, source_qualified, target_qualified, kind, line, weight, confidence

flows:        id, name, entry_point, criticality, node_chain, created_at
flow_memberships:  node_id, flow_id

communities:  id, name, label, cohesion, size

file_meta:    file_path, hash, mtime, language, parsed_at
```

### memory.db

```
documents:    id, content, wing, room, hall, source, importance, filed_at
decisions:    id, topic, category, decision, rationale, status, confidence, importance
facts:        id, subject, predicate, object, valid_from, valid_to, confidence
patterns:     id, task_type, pattern, wing, room, hit_count, effectiveness
entities:     id, name, kind, code, properties, first_seen, last_seen
prompts:      id, session_id, task_type, user_input, outcome, tokens_used
plans:        id, title, size, status, steps_json, current_step
wiki_pages:   slug, namespace, title, content, freshness
skill_meta:   file_path, generated_at, trigger, content_hash
```
