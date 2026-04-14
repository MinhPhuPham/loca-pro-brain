# Architecture Overview

## System Design

locapb is a local-first MCP server with 5 layers. The graph and memory engines are **bridged** — graph topology expands memory search, and memory decisions feed back into skill generation.

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 5: Brain Router                                          │
│  Intent → Size → Graph Context → Memory → Skills → Assemble    │
│  Single entry point: analyze()  Measured: 9.2ms, 585 tokens    │
├────────────┬────────────────────┬──────────────────────────────┤
│ Layer 1    │ Layer 2            │ Layer 4                      │
│ Code Graph │ Memory Palace      │ Skill Generator              │
│            │                    │                              │
│ graph.db   │ memory.db          │ skills/*.md                  │
│ 490 nodes  │ Wing/Room/Hall     │ 16 files, 3,857 tokens      │
│ 2,933 edges│ 4-layer stack      │ auto-generated               │
│ 33 clusters│ graph-expanded L2  │                              │
└────────────┴────────────────────┴──────────────────────────────┘
      ↑ graph boosts memory          ↑ memory feeds skills
      └────── bridged ───────────────┘
```

## Data Flow

```
User prompt
    │
    ▼
Brain Router
    ├── 1. INTENT:   classify_intent() → bug_fix, resolver, single_function    (rule-based)
    ├── 2. SIZE:     size_task() → small/medium/big                            (5-factor score)
    ├── 3. GRAPH:    get_impact_radius() → 11 affected nodes, 2.7ms           (recursive CTE BFS)
    ├── 4. MEMORY:   gather(L0+L1+L2) → identity + decisions + expanded search (graph-expanded)
    ├── 5. SKILLS:   select_skills() → CONVENTIONS + module doc               (intent-scoped)
    ├── 6. ASSEMBLE: assemble_payload() → 585 tokens within 2,000 budget      (priority-ordered)
    ├── 7. WORKFLOW: suggested_workflow → step-by-step guide                   (per task type)
    └── 8. LEARN:    post_prompt_learning() → extract decisions/facts          (automatic)
           │
           ▼
    Memory writes: decisions superseded, facts invalidated, patterns reinforced
           │
           ▼
    Next prompt gets richer context (without re-reading code)
```

## The Graph↔Memory Bridge

The graph and memory don't operate separately — they're connected:

| Direction | How | Example |
|-----------|-----|---------|
| Graph → Memory search | L2 expands keywords with graph callees | Ask about `processPayment` → also searches for "stripe", "charge" |
| Graph → Memory learning | `locapb learn` maps git diff → graph nodes → memory facts | "processPayment lines 42-45 changed → affects refund flow" |
| Memory → Skills | Decisions + patterns feed CONVENTIONS.md, WORKFLOWS.md | "use guard clauses" → appears in skill files |
| Graph → Risk | 5-factor risk scoring uses graph topology | Callers, tests, flows, communities, security keywords |
| Graph → Side effects | Parser detects WRITES_DB, CALLS_EXTERNAL, RAISES | "processPayment WRITES_DB via session.commit" |

## Layer Summary

### Layer 1: Code Graph (`locapb/graph/`)

**19 files, 3,535 lines** — 11 languages, parallel parsing, cross-file resolution

| Component | Lines | What it does |
|-----------|-------|-------------|
| store.py | 558 | SQLite WAL, nodes/edges/flows/communities, BFS recursive CTE, FTS5 |
| parser.py | 727 | Tree-sitter AST → nodes + edges, side-effect detection, decorated_definition support |
| resolver.py | 287 | Cross-file call resolution: 3-pass, import-aware scoring (31% → internal calls) |
| incremental.py | 380 | Parallel parsing (8 workers), SHA-256 skip, .locapbignore, dependent file discovery |
| risk.py | 145 | 5-factor scoring: callers(0.25), transitive_tests(0.25), security(0.15), flows(0.15), crossing(0.20) |
| communities.py | 266 | Leiden clustering (weighted edges) + oversized split (>50) + file-based fallback |
| flows.py | 178 | Entry-point detection (3 criteria), flow tracing, 3-factor criticality |
| god_nodes.py | 42 | Top-N most-connected entities (excludes File/CONTAINS) |
| export_html.py | 331 | Interactive vis.js: force-directed, search, risk badges, community toggle |
| languages/ | 680 | Python, TypeScript/JS, Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin |

**Edge types** (12 total, 7 structural + 5 side-effect):

| Edge | Weight | Purpose |
|------|--------|---------|
| CALLS | 1.0 | Function call |
| INHERITS | 0.8 | Class inheritance |
| IMPLEMENTS | 0.7 | Interface/protocol conformance |
| DEPENDS_ON | 0.6 | Module dependency |
| IMPORTS_FROM | 0.5 | Import statement |
| TESTED_BY | 0.4 | Test → target mapping |
| CONTAINS | 0.3 | File → class → method nesting |
| WRITES_DB | — | Side effect: database write (session.commit, .save) |
| CALLS_EXTERNAL | — | Side effect: external API call (httpx, requests) |
| RAISES | — | Side effect: exception raised |
| EMITS_EVENT | — | Side effect: event emitted |
| WRITES_FILE | — | Side effect: file write |

### Layer 2: Memory Palace (`locapb/memory/`)

**6 files, 2,377 lines** — hierarchical, graph-expanded, self-learning

| Component | Lines | What it does |
|-----------|-------|-------------|
| store.py | 1,023 | SQLite: documents(Wing/Room/Hall), decisions, facts(temporal), patterns, wiki, plans |
| layers.py | 228 | 4-layer stack: L0(identity+protocol), L1(importance-scored), L2(graph-expanded), L3(RRF) |
| hierarchy.py | 187 | Wing/Room/Hall assignment, importance×0.7+recency×0.3, freshness badges, dedup |
| learning.py | 370 | Session learning: git diff → line-range → function-level → BFS → AI summary → memory |
| extractor.py | 320 | Rule-based: 12 decision signals, 5 entity patterns, 3 fact patterns, outcome detection |
| vectors.py | 213 | VectorBackend protocol: FTS5 default, ChromaDB optional |

**Self-learning lifecycle** (verified 9/9 checks):

| Step | What happens | Verified |
|------|-------------|----------|
| Extract decisions | "use guard clauses" → decision with importance=0.72 | PASS |
| Extract entities | "Alice owns auth" → Alice (person) | PASS |
| Extract facts | "payment uses Stripe" → temporal fact | PASS |
| Supersede conflicts | "use Redis" → "switch to Memcached" → Redis superseded | PASS |
| Invalidate facts | "Alice owns auth" → "Alice owns payment" → old fact ended | PASS |
| Reinforce patterns | Success +0.10, failure -0.15 effectiveness | PASS |
| Questions don't pollute | "how does X work" → 0 new decisions | PASS |
| Memory bounded | 25 prompts → 2 decisions, 4 KB | PASS |
| Duplicate prevention | Same decision twice → stored once | PASS |

### Layer 4: Skill Generator (`locapb/skills/`)

**2 files, 557 lines** — 16 auto-generated files, token-budgeted

| File | Max tokens | Source |
|------|-----------|--------|
| ARCHITECTURE.md | 800 | Graph communities + god nodes + decisions |
| CONVENTIONS.md | 300 | Memory decisions + AST naming patterns (snake_case 38/50) |
| GRAPH_REPORT.md | 1,000 | Full audit: stats, risks, confidence, gaps |
| RISK-ZONES.md | 200 | Top nodes by risk + untested functions |
| DEPENDENCY-MAP.md | 300 | Cross-community import edges |
| TEST-MAP.md | 200 | Test→target mappings |
| WORKFLOWS.md | 400 | Success patterns by task type |
| ERROR-PATTERNS.md | 200 | Failure history |
| modules/*.md | 400 each | Per-community: functions, classes, tests |

### Layer 5: Brain Router (`locapb/brain/`)

**8 files, 1,532 lines** — orchestrator with workflow templates

| Component | Lines | What it does |
|-----------|-------|-------------|
| router.py | 174 | 8-step analyze() pipeline + 7 workflow templates |
| intent.py | 180 | Rule-based: 8 types, graph FTS fallback for keyword search |
| sizer.py | 74 | 5-factor scoring → small(≤2) / medium(3-5) / big(6+) |
| assembler.py | 190 | Token-budgeted: standard + compact(AAAK) + minimal formats |
| skill_selector.py | 102 | Context-scoped: CONVENTIONS always, module by target, errors for bug_fix |
| planner.py | 212 | Graph-based steps with risk + test criteria, saved as skill files |
| post_prompt.py | 210 | Auto-extract decisions/facts, classify task type, reinforce patterns |
| skill_suggester.py | 375 | Match repo → 195 claude-skills (keyword + optional LLM) |

## File Structure

**49 modules, 11,231 lines**

```
locapb/
├── cli.py                          # 829  CLI: 15 commands (init, build, learn, graph, serve...)
├── __main__.py                     #   6  python -m locapb entry point
│
├── core/                           #         Foundation (820 lines)
│   ├── config.py                   # 157  TOML config loader (global + workspace, deep-merge)
│   ├── workspace.py                # 159  Git root detection, workspace hash, directory management
│   ├── providers.py                # 460  LLM: Ollama → LM Studio → OpenRouter → Direct API → None
│   ├── tokens.py                   #  22  Token estimation (char/4) + truncation
│   └── security.py                 #  22  Path traversal prevention
│
├── graph/                          #         Layer 1: Code Graph (3,535 lines)
│   ├── store.py                    # 558  SQLite graph: nodes, edges(12 kinds), BFS CTE, FTS5
│   ├── parser.py                   # 727  Tree-sitter AST → nodes + edges + side-effect detection
│   ├── resolver.py                 # 287  Cross-file resolution: 3-pass, import-aware, func-level
│   ├── incremental.py              # 380  Parallel build (8 workers), .locapbignore, dependents
│   ├── risk.py                     # 145  5-factor scoring with transitive test coverage (3-hop)
│   ├── communities.py              # 266  Leiden (weighted) + oversized split + file-based fallback
│   ├── flows.py                    # 178  Entry-point detection, flow tracing, criticality
│   ├── god_nodes.py                #  42  Top-N most-connected entities
│   ├── export_html.py              # 331  Interactive vis.js graph visualization
│   └── languages/                  #  680  11 language configs (config-driven dispatch)
│       ├── python_lang.py          #       function_definition, class_definition, decorated_definition
│       ├── typescript_lang.py      #       function_declaration, class/interface, export wrapping
│       ├── swift_lang.py           #       function_declaration, class/protocol, init_declaration
│       ├── kotlin_lang.py          #       function_declaration, class/object, companion objects
│       └── ...                     #       Go, Rust, Java, C#, Ruby, PHP
│
├── memory/                         #         Layer 2: Memory Palace (2,377 lines)
│   ├── store.py                    #1023  Documents(Wing/Room/Hall), decisions, temporal facts, wiki
│   ├── layers.py                   # 228  4-layer stack: L0+protocol, L1+importance, L2+graph, L3+RRF
│   ├── hierarchy.py                # 187  Wing/Room/Hall assignment, importance scoring, freshness
│   ├── learning.py                 # 370  Session learning: diff ranges → function-level → BFS → memory
│   ├── extractor.py                # 320  12 decision signals, 5 entity patterns, outcome detection
│   └── vectors.py                  # 213  FTS5 default, ChromaDB optional
│
├── skills/                         #         Layer 4: Skill Generator (557 lines)
│   ├── generator.py                # 454  Orchestrator: 8 skill types + regeneration triggers
│   └── report.py                   # 103  GRAPH_REPORT.md: 7-section audit trail
│
├── brain/                          #         Layer 5: Brain Router (1,532 lines)
│   ├── router.py                   # 174  8-step analyze() + 7 workflow templates
│   ├── intent.py                   # 180  8 task types, graph FTS fallback for keywords
│   ├── sizer.py                    #  74  5-factor → small/medium/big
│   ├── assembler.py                # 190  standard + compact(AAAK) + minimal formats
│   ├── skill_selector.py           # 102  Intent-scoped skill loading
│   ├── planner.py                  # 212  Graph-based step-by-step plans
│   ├── post_prompt.py              # 210  Auto-extraction + pattern reinforcement
│   └── skill_suggester.py          # 375  Match repo → 195 claude-skills
│
├── server/                         #         MCP Interface (590 lines)
│   └── main.py                     # 590  34 MCP tools + graph↔memory bridge in MemoryStack
│
├── hooks/                          #         Agent Integration (394 lines)
│   ├── claude_code.py              # 212  PreToolUse + PostToolUse + Stop + hook script generator
│   ├── codex.py                    #  75  .codex/config.toml + AGENTS.md
│   ├── cursor.py                   #  68  .cursor/mcp.json + .cursorrules
│   └── generic.py                  #  39  Print MCP config JSON for any agent
│
├── skills_control/                 #         User Skills (344 lines)
│   └── registry.py                 # 344  Install/remove/list from GitHub or local + per-workspace
│
└── catalog/                        #         Skills Catalog (253 lines)
    └── fetcher.py                  # 253  Clone/sync claude-skills repo, index SKILL.md frontmatter
```

## Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Database | SQLite WAL | Zero-dep, portable, recursive CTE for graph BFS |
| Parsing | Tree-sitter | Multi-language AST, 11 languages, parallel |
| Search | FTS5 default | Zero-dep; ChromaDB optional for semantic |
| LLM | Ollama → LM Studio → OpenRouter → Direct → None | Free local-first, works without any LLM |
| Memory | Wing/Room/Hall + importance scoring | +34pp recall (MemPalace benchmark) |
| Graph↔Memory | L2 expanded by graph callees | Asking about function X also finds memories about X's callees |
| Edge confidence | EXTRACTED/INFERRED/AMBIGUOUS | Separate certain vs uncertain relationships |
| Side effects | WRITES_DB/CALLS_EXTERNAL/RAISES | Graph answers "what does it DO" not just "what does it call" |
| Parallel parsing | ProcessPoolExecutor 8 workers | 3-5x speedup, SHA-256 skip unchanged |
| Memory pruning | Top-10 × top-5 cap + 30-day expiry | Prevents unbounded fact growth |
| Session learning | Line-range diff → function-level | "line 42-45 changed" not "file changed" |
| Dependent discovery | 2-hop reverse BFS on imports | Changed file → re-parse files that import it |
| Transitive tests | 3-hop recursive CTE | test_checkout → checkout → processPayment = covered |
| Compact format | AAAK-style (module|func|risk) | ~30 tokens/function for large blast radius |

## Performance (measured on locapb's own 64-file codebase)

| Operation | Time | Notes |
|-----------|------|-------|
| Full build | 0.9s | 64 files, parallel, includes resolve + communities + risk |
| analyze() | 9.2ms | Intent → graph → memory → skills → assemble (585 tokens) |
| BFS depth=2 | 2.7ms | Recursive CTE on 490 nodes |
| FTS search | 0.1ms | SQLite FTS5 |
| Memory gather | 0.2ms | L0 + L1 + L2 with graph expansion |
| Incremental update | 0.1s | Only changed files + dependents |
| Session learning | 0.2s | Git diff → line-range → function-level → memory |

## Database Schemas

### graph.db

```
nodes:        id, qualified_name, kind, name, file_path, line_start, line_end,
              file_hash, params, return_type, modifiers, community_id, risk_score,
              confidence (EXTRACTED|INFERRED|AMBIGUOUS), extra

edges:        id, source_qualified, target_qualified, kind (12 types), line,
              weight, confidence
              Structural: CALLS, IMPORTS_FROM, INHERITS, IMPLEMENTS, CONTAINS,
                          TESTED_BY, DEPENDS_ON
              Side-effect: WRITES_DB, CALLS_EXTERNAL, RAISES, EMITS_EVENT, WRITES_FILE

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
