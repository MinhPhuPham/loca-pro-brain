# Architecture Overview

## System Design

locapb is a local-first MCP server that learns from **6 knowledge sources** (code, docstrings, docs, conversation, git changes, commits) and delivers surgical context via a 5-layer architecture.

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 5: Brain Router                                          │
│  Intent → Size → Graph → Memory → Skills → Assemble (~800 tok) │
│  Single entry point: analyze()  Measured: 5.8ms                 │
├──────────────┬───────────────────┬─────────────────────────────┤
│ Layer 1      │ Layer 2           │ Layer 4                     │
│ Code Graph   │ Memory Palace     │ Skill Generator             │
│ graph.db     │ memory.db         │ skills/*.md                 │
│ 498 nodes    │ 6 knowledge src   │ 17 auto-generated           │
│ 3,050 edges  │ graph-expanded L2 │ 226 docstrings              │
│ 12 edge types│ 172 doc sections  │ reconciliation              │
└──────────────┴───────────────────┴─────────────────────────────┘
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

**10 files + 10 language configs, 3,646 lines**

Parses source code with Tree-sitter, builds a SQLite graph of function relationships.

| Component | File | Lines | What it does |
|-----------|------|-------|-------------|
| Store | `store.py` | 581 | SQLite schema, upsert, BFS recursive CTE, FTS5 |
| Parser | `parser.py` | 754 | Tree-sitter AST → nodes + edges (10 languages) |
| Resolver | `resolver.py` | 286 | Cross-file call resolution, FTS5 lookup + scoring |
| Incremental | `incremental.py` | 423 | Parallel parsing (8 workers), SHA-256 skip, dependent discovery, watch mode |
| Risk | `risk.py` | 148 | 5-factor scoring: callers, tests, security, flows, crossing |
| Communities | `communities.py` | 265 | Leiden clustering + oversized split + file-based fallback |
| Flows | `flows.py` | 177 | Entry-point detection, flow tracing, criticality |
| God Nodes | `god_nodes.py` | 41 | Top-N most-connected entities (excludes File/CONTAINS) |
| Export HTML | `export_html.py` | 330 | Interactive vis.js graph visualization |
| Languages | `languages/*.py` | 10 files | Python, TypeScript/JS, Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin |

### Layer 2: Memory Palace (`locapb/memory/`)

**6 files, 2,609 lines**

Persistent memory with hierarchical metadata. Learns from every session.
Graph-connected to enable topology-aware retrieval.

| Component | File | Lines | What it does |
|-----------|------|-------|-------------|
| Store | `store.py` | 1,022 | Documents, decisions, facts, patterns, wiki pages, plans, entities |
| Layers | `layers.py` | 253 | 4-layer stack: L0 identity → L1 decisions → L2 graph-expanded recall → L3 RRF deep search |
| Hierarchy | `hierarchy.py` | 186 | Wing/Room/Hall assignment, importance scoring, freshness, dedup |
| Learning | `learning.py` | 387 | Session learning: git diff → line-range mapping → graph BFS → AI summary → memory |
| Extractor | `extractor.py` | 311 | Rule-based: 9 decision signals, 5 entity patterns, outcome detection |
| Vectors | `vectors.py` | 212 | VectorBackend protocol: FTS5 default, ChromaDB optional |

### Layer 4: Skill Generator (`locapb/skills/`)

**2 files, 555 lines**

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

**8 files, 1,541 lines**

Orchestrates all layers. Single entry point: `analyze()`.

| Component | File | Lines | What it does |
|-----------|------|-------|-------------|
| Router | `router.py` | 173 | 6-step pipeline + workflow templates |
| Intent | `intent.py` | 179 | Rule-based: 8 task types, 6 actions, 4 scopes |
| Sizer | `sizer.py` | 73 | small (≤2) / medium (3-5) / big (6+) |
| Assembler | `assembler.py` | 207 | Token-budgeted assembly (2,000 cap) + compact graph format |
| Skill Selector | `skill_selector.py` | 101 | Context-scoped skill loading |
| Planner | `planner.py` | 211 | Graph-based step-by-step plans |
| Post-prompt | `post_prompt.py` | 206 | Auto-extraction of decisions/facts |
| Skill Suggester | `skill_suggester.py` | 374 | Match repo → 195 claude-skills |

## Core Foundation (`locapb/core/`)

**5 files, 844 lines**

| File | Lines | What it does |
|------|-------|-------------|
| `config.py` | 156 | TOML config loader (global + workspace, deep-merge) |
| `workspace.py` | 158 | Git root detection, workspace hash, directory management |
| `providers.py` | 459 | LLM: Ollama → LM Studio → OpenRouter → Direct API → None |
| `tokens.py` | 21 | Token estimation (char/4) + truncation |
| `security.py` | 21 | Path traversal prevention |

## File Structure

**49 modules, 11,628 lines**

```
locapb/
├── cli.py                          # 822  CLI: init, build, learn, update, serve, watch, status, gain, hooks, skills
├── __main__.py                     #   5  python -m locapb entry point
│
├── core/                           #         Foundation (844 lines)
│   ├── config.py                   # 156  TOML config loader (global + workspace, deep-merge)
│   ├── workspace.py                # 158  Git root detection, workspace hash, directory management
│   ├── providers.py                # 459  LLM: Ollama → LM Studio → OpenRouter → Direct API → None
│   ├── tokens.py                   #  21  Token estimation (char/4) + truncation
│   └── security.py                 #  21  Path traversal prevention
│
├── graph/                          #         Layer 1: Code Graph (3,646 lines)
│   ├── store.py                    # 581  SQLite graph: nodes, edges, BFS recursive CTE, FTS5
│   ├── parser.py                   # 754  Tree-sitter AST → nodes + edges (10 languages)
│   ├── resolver.py                 # 286  Cross-file call resolution (FTS5 + import context)
│   ├── incremental.py              # 423  Parallel build (8 workers), SHA-256 skip, dependent discovery
│   ├── risk.py                     # 148  5-factor risk scoring
│   ├── communities.py              # 265  Leiden clustering + oversized split + file-based fallback
│   ├── flows.py                    # 177  Entry-point detection, call chain tracing, criticality
│   ├── god_nodes.py                #  41  Top-N most-connected entities
│   ├── export_html.py              # 330  Interactive vis.js graph visualization
│   └── languages/                  #         Tree-sitter language configs
│       ├── __init__.py             # ~114 Language registry + auto-import
│       ├── python_lang.py          #  59  Python: function_definition, class_definition, imports
│       ├── typescript_lang.py      #  68  TypeScript/JavaScript: function, class, arrow functions
│       ├── go_lang.py              #  48  Go: function_declaration, type_declaration, imports
│       ├── rust_lang.py            #  51  Rust: function_item, struct/enum/trait/impl, use
│       ├── java_lang.py            #  45  Java: method_declaration, class_declaration
│       ├── csharp_lang.py          #  50  C#: method_declaration, class_declaration
│       ├── ruby_lang.py            #  44  Ruby: method, class, module
│       ├── php_lang.py             #  50  PHP: function_definition, class_declaration
│       ├── swift_lang.py           #  48  Swift: function_declaration, class_declaration
│       └── kotlin_lang.py          #  48  Kotlin: function_declaration, class_declaration
│
├── memory/                         #         Layer 2: Memory Palace (2,609 lines)
│   ├── store.py                    #1022  SQLite: documents, decisions, facts, patterns, wiki, plans
│   ├── layers.py                   # 253  4-layer stack (L0-L3), graph-expanded L2, RRF deep search
│   ├── hierarchy.py                # 186  Wing/Room/Hall assignment, importance scoring, freshness
│   ├── learning.py                 # 387  Session learning: git diff → graph map → AI summary → memory
│   ├── extractor.py                # 311  Rule-based: 9 decision signals, 5 entity patterns, outcomes
│   └── vectors.py                  # 212  VectorBackend protocol: FTS5 default, ChromaDB optional
│
├── skills/                         #         Layer 4: Skill Generator (557 lines)
│   ├── generator.py                # 453  Orchestrator: generates ARCHITECTURE, CONVENTIONS, modules...
│   └── report.py                   # 102  GRAPH_REPORT.md: stats, god nodes, risks, confidence, gaps
│
├── brain/                          #         Layer 5: Brain Router (1,541 lines)
│   ├── router.py                   # 173  analyze() pipeline: intent → size → graph → memory → skills
│   ├── intent.py                   # 179  Rule-based: 8 task types, 6 actions, 4 scopes
│   ├── sizer.py                    #  73  Score 5 factors → small (≤2) / medium (3-5) / big (6+)
│   ├── assembler.py                # 207  Token-budgeted assembly (2,000 cap) + compact graph format
│   ├── skill_selector.py           # 101  Load only relevant skills per intent scope
│   ├── planner.py                  # 211  Graph-based step-by-step plans for medium/big tasks
│   ├── post_prompt.py              # 206  Auto-extract decisions/facts after every analyze()
│   └── skill_suggester.py          # 374  Match repo profile → 195 claude-skills (keyword + LLM)
│
├── server/                         #         MCP Interface
│   └── main.py                     # 589  MCP stdio server: 34 tools registered + dispatched
│
├── hooks/                          #         Agent Integration
│   ├── claude_code.py              # 211  Claude Code: PreToolUse/PostToolUse/Stop + hook script
│   ├── codex.py                    #  74  Codex: .codex/config.toml + AGENTS.md
│   ├── cursor.py                   #  67  Cursor: .cursor/mcp.json + .cursorrules
│   └── generic.py                  #  38  Print MCP config JSON for any agent
│
├── skills_control/                 #         User Skills Management
│   └── registry.py                 # 343  Install/uninstall skills from GitHub/local, JSON registry
│
└── catalog/                        #         Skills Catalog
    └── fetcher.py                  # 252  Clone/sync claude-skills repo, index SKILL.md frontmatter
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
        │   ├── entities/           # Entity-specific skill docs
        │   └── plans/              # Saved execution plans
        ├── user-skills/            # Installed user skills (GitHub/local/catalog)
        │   ├── skills-registry.json # Installed skills index
        │   └── <skill-name>/       # Skill folder: SKILL.md + references/
        ├── snapshots/              # Named context snapshots
        └── cache/                  # SHA-256 parse cache
```

## Key Design Patterns (from MemPalace + CRG)

| Pattern | Source | Where Implemented |
|---------|--------|------------------|
| BFS recursive CTE | CRG | `graph/store.py` — blast radius in <2ms |
| Leiden clustering + oversized split | CRG | `graph/communities.py` — weighted edges, >50 split |
| 5-factor risk scoring | CRG | `graph/risk.py` — callers, tests, security, flows, crossing |
| Parallel parsing (ProcessPoolExecutor) | CRG | `graph/incremental.py` — 8 workers, SHA-256 skip |
| Dependent file discovery (2-hop BFS) | CRG | `graph/incremental.py` — IMPORTS_FROM reverse BFS |
| L0-L3 memory stack | MemPalace | `memory/layers.py` — budget-controlled layers |
| Wing/Room/Hall hierarchy (+34pp recall) | MemPalace | `memory/hierarchy.py` — 11 room keyword sets |
| Importance × recency scoring (0.7/0.3) | MemPalace | `memory/hierarchy.py` — L1 decision ranking |
| Temporal facts (valid_from/valid_to) | MemPalace | `memory/store.py` — `store_fact_with_invalidation()` |
| RRF hybrid search (FTS5 + vector) | MemPalace | `memory/layers.py` — L3 deep search, k=60 |
| Graph-boosted memory search | MemPalace closet pattern | `memory/layers.py` — L2 expands keywords from graph callees |
| Compact graph format | MemPalace AAAK | `brain/assembler.py` — `_format_graph_compact()` |
| Token-budgeted assembly | Custom | `brain/assembler.py` — priority-ordered, 2,000 cap |
| Post-prompt auto-learning | Custom | `brain/post_prompt.py` — extract from every conversation |
| Fact pruning (30-day expiry) | Custom | `memory/learning.py` — prevents unbounded growth |
| FTS5 synced with triggers | CRG | `graph/store.py` — auto-sync on INSERT/UPDATE/DELETE |
| Atomic file update (delete + insert) | CRG | `graph/incremental.py` — per-file re-parse |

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
| Graph→Memory bridge | MemoryStack accepts GraphStore | L2 search expands keywords from graph callees |
| Compact format | AAAK-style function summaries | ~30 tokens/function vs ~200 for standard view |

## Database Schemas

### graph.db

```
schema_version:  version, applied_at

nodes:        id, qualified_name, kind, name, file_path, line_start, line_end,
              file_hash, params, return_type, modifiers, community_id, risk_score,
              confidence (EXTRACTED|INFERRED|AMBIGUOUS), extra, updated_at

edges:        id, source_qualified, target_qualified, kind, line, weight, confidence

flows:        id, name, entry_point, criticality, node_chain, created_at
flow_memberships:  node_id, flow_id

communities:  id, name, label, cohesion, size

file_meta:    file_path, hash, mtime, language, parsed_at

nodes_fts:    (FTS5 virtual table on qualified_name, name, file_path)
```

### memory.db

```
schema_version:    version, applied_at

documents:         id, content, wing, room, hall, source, importance, filed_at, source_file
decisions:         id, topic, category, decision, rationale, status, confidence, importance, source_doc
facts:             id, subject, predicate, object, valid_from, valid_to, confidence, source_doc
patterns:          id, task_type, pattern, wing, room, hit_count, effectiveness
entities:          id, name, kind, code, properties, first_seen, last_seen
prompts:           id, session_id, task_type, user_input, intent_json, files_touched,
                   nodes_involved, outcome, outcome_note, tokens_used, plan_id
plans:             id, title, task_type, size, status, steps_json, total_steps, current_step
wiki_pages:        slug, namespace, title, content, sources, last_updated, freshness
context_snapshots: id, timestamp, label, data_json, tokens
skill_meta:        file_path, generated_at, trigger, content_hash

decisions_fts:     (FTS5 on topic, decision, rationale)
facts_fts:         (FTS5 on subject, predicate, object)
documents_fts:     (FTS5 on content, wing, room, hall)
wiki_pages_fts:    (FTS5 on title, content, namespace)
```
