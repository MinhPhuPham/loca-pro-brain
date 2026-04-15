# Code Graph (Layer 1)

## Overview

The code graph parses source code with Tree-sitter, extracts docstrings, builds a SQLite knowledge graph of function relationships with 12 edge types (including side-effects), and provides BFS-based impact analysis.

**10 files + 10 language configs, 3,646 lines**

```
locapb/graph/
├── store.py         # 581 lines — SQLite schema, BFS recursive CTE, FTS5
├── parser.py        # 754 lines — Tree-sitter AST → nodes + edges
├── resolver.py      # 286 lines — Cross-file call resolution (post-parse)
├── incremental.py   # 423 lines — Parallel build, SHA-256 skip, dependent discovery
├── risk.py          # 148 lines — 5-factor risk scoring
├── communities.py   # 265 lines — Leiden clustering + file-based fallback
├── flows.py         # 177 lines — Entry-point detection + flow tracing
├── god_nodes.py     #  41 lines — Top-N most-connected entities
├── export_html.py   # 330 lines — Interactive vis.js graph visualization
└── languages/       #             Tree-sitter configs (10 languages)
    ├── python_lang.py, typescript_lang.py, go_lang.py
    ├── rust_lang.py, java_lang.py, csharp_lang.py
    ├── ruby_lang.py, php_lang.py, swift_lang.py
    └── kotlin_lang.py
```

## Schema (graph.db)

### Nodes (5 kinds)

```sql
CREATE TABLE nodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    qualified_name  TEXT UNIQUE NOT NULL,           -- "file.py::Class.method"
    kind            TEXT NOT NULL,                   -- File | Class | Function | Test | Type
    name            TEXT NOT NULL,                   -- short name
    file_path       TEXT NOT NULL,
    line_start      INTEGER,
    line_end        INTEGER,
    file_hash       TEXT,                            -- SHA-256 for skip-check
    params          TEXT,                            -- parameter signature
    return_type     TEXT,
    modifiers       TEXT,                            -- JSON: ["async","static","public"]
    community_id    INTEGER REFERENCES communities(id),
    risk_score      REAL DEFAULT 0.0,                -- computed by risk.py
    confidence      TEXT DEFAULT 'EXTRACTED',         -- EXTRACTED | INFERRED | AMBIGUOUS
    extra           TEXT,                            -- JSON blob for extras
    updated_at      TEXT DEFAULT (datetime('now'))
);
```

**Indexes:** `file_path`, `kind`, `name`, `community_id`, `risk_score DESC`

### Edges (12 kinds)

```sql
CREATE TABLE edges (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    source_qualified  TEXT NOT NULL,
    target_qualified  TEXT NOT NULL,
    kind              TEXT NOT NULL,    -- see below
    line              INTEGER,          -- call site line number
    weight            REAL DEFAULT 1.0,
    confidence        TEXT DEFAULT 'EXTRACTED',
    UNIQUE(source_qualified, target_qualified, kind)
);
```

**Edge kinds and weights:**

| Kind | Weight | Purpose |
|------|--------|---------|
| `CALLS` | 1.0 | Function calls (strongest coupling) |
| `INHERITS` | 0.8 | Class inheritance |
| `IMPLEMENTS` | 0.7 | Interface implementation |
| `DEPENDS_ON` | 0.6 | Module dependency |
| `IMPORTS_FROM` | 0.5 | Import statement |
| `TESTED_BY` | 0.4 | Test → production (weaker) |
| `CONTAINS` | 0.3 | File → function, class → method |
| `WRITES_DB` | — | Side-effect: database writes |
| `CALLS_EXTERNAL` | — | Side-effect: external API calls |
| `RAISES` | — | Side-effect: exception raising |
| `EMITS_EVENT` | — | Side-effect: event emission |
| `WRITES_FILE` | — | Side-effect: file system writes |

### Supporting Tables

```sql
flows:             id, name, entry_point, criticality, node_chain, created_at
flow_memberships:  node_id, flow_id
communities:       id, name, label, cohesion, size
file_meta:         file_path, hash, mtime, language, parsed_at
```

### FTS5 Search Index

FTS5 virtual table on `qualified_name`, `name`, `file_path` — synced automatically via triggers (INSERT/UPDATE/DELETE).

## Tree-sitter Parser (`parser.py`)

### Language Config Pattern

Each language defines 4 node-type categories via a `LanguageConfig` dataclass:

```python
@dataclass
class LanguageConfig:
    class_types: set[str]      # AST types → Class node
    func_types: set[str]       # AST types → Function node
    import_types: set[str]     # AST types → IMPORTS_FROM edge
    call_types: set[str]       # AST types → CALLS edge
```

Example (Python):
```python
LanguageConfig(
    class_types={"class_definition"},
    func_types={"function_definition"},
    import_types={"import_statement", "import_from_statement"},
    call_types={"call"},
)
```

### Qualified Name Format

Every node gets a globally unique name: `"file_path::ClassName.method_name"`.

```python
# Top-level function:  "src/payment.py::process_payment"
# Class method:        "src/payment.py::PaymentService.process_payment"
# File node:           "src/payment.py"
```

### Node Extraction

The parser walks the Tree-sitter CST recursively, dispatching on node type:

1. **Class nodes** — Extract name, superclass (→ INHERITS edge), body
2. **Function nodes** — Extract name, params, return_type, decorators, modifiers
3. **Import edges** — Extract module path (→ IMPORTS_FROM edge)
4. **Call edges** — Extract callee name (→ CALLS edge, resolved later)
5. **CONTAINS edges** — File → functions, class → methods

### 10 Languages Supported

Python, TypeScript/JavaScript, Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin

## Call Resolver (`resolver.py`)

Post-parse pass that resolves unresolved CALLS edges to their qualified node targets:

```
Algorithm:
1. Find all CALLS edges where target is NOT a known qualified_name
2. For each unresolved target:
   a. Extract short name (last segment of dotted path)
   b. Look up in name index (pre-built: short_name → [qualified_names])
   c. If not found, FTS5 search for candidates
   d. Score candidates by context:
      - same-file     (+100)
      - imported       (+60)
      - same-community (+20)
      - same-class     (+40)
   e. Update edge with best match + confidence level
3. Cap at 5,000 edges to prevent O(N²) blowup
```

**Confidence levels:** EXTRACTED (direct match), INFERRED (scored), AMBIGUOUS (multiple close matches)

## Blast Radius — BFS (`store.py`)

Recursive CTE for bidirectional BFS. Runs entirely inside SQLite — no Python-side graph objects.

```
get_impact_radius(targets, depth=2, limit=200, detail_level="standard")
    │
    ├── Forward BFS: target → callees (CALLS, IMPORTS_FROM edges)
    ├── Backward BFS: callers → target (CALLS, IMPORTS_FROM edges)
    └── Returns: ImpactResult(seeds, forward, backward, all_nodes)

Detail levels:
  - "standard": full results (up to 200 nodes)
  - "minimal": top 5 per direction (~100 tokens vs ~800)
```

Performance: <2ms for 2-hop BFS on 27,000-node graphs.

## Risk Scoring (`risk.py`)

5-factor scoring, each normalized 0.0–1.0, weighted sum:

| Factor | Weight | Source |
|--------|--------|--------|
| Callers | 0.25 | Normalized by max caller count |
| Test coverage | 0.25 | 0.0 if tested (transitive 3-hop), 1.0 if not |
| Security | 0.15 | Keyword match: auth, password, token, sql, payment... |
| Flows | 0.15 | 1.0 if on any execution flow, else 0.0 |
| Community crossing | 0.20 | Count of cross-community callers / 3 |

**Test coverage is transitive:** Uses a recursive CTE (3-hop) — if `test_checkout` calls `process_order` which calls `process_payment`, then `process_payment` is transitively covered.

## Community Detection (`communities.py`)

### Primary: Leiden Clustering (igraph)

```python
# Weighted directed graph from edges
EDGE_WEIGHTS = {
    "CALLS": 1.0, "INHERITS": 0.8, "IMPLEMENTS": 0.7,
    "DEPENDS_ON": 0.6, "IMPORTS_FROM": 0.5, "TESTED_BY": 0.4, "CONTAINS": 0.3,
}

# Leiden with modularity objective, iterate until convergence
partition = g.community_leiden(objective_function="modularity", weights=weights, n_iterations=-1)

# Oversized communities (>50 nodes) split recursively at resolution=1.5
```

### Fallback: File-Based Clustering

When igraph is not installed, groups nodes by top-level directory.

### Cohesion Score

`cohesion = internal_edges / total_outgoing_edges` per community.

## Incremental Build (`incremental.py`)

### 3 Update Modes

| Mode | Trigger | Speed | What it parses |
|------|---------|-------|---------------|
| `full_build()` | First-time or `--force` | ~10s for 500 files | ALL files |
| `incremental_update()` | `locapb update` / git commit | <2s | Changed files + dependents |
| `watch` | `locapb watch` | 300ms debounce | File watcher (FSEvents/inotify) |

### Full Build Algorithm

```
1. Collect all parseable source files (respect .locapbignore + config patterns)
2. SHA-256 hash check — skip unchanged files
3. Parse in parallel (ProcessPoolExecutor, 8 workers max)
4. Store atomically: delete old nodes → insert new (per-file)
5. Post-processing: flows, communities, FTS rebuild, risk scoring, skill generation
```

### Incremental Algorithm

```
1. git diff --name-only HEAD~1 → changed files
   git ls-files --others --exclude-standard → untracked files
2. _find_dependents(): 2-hop reverse BFS on IMPORTS_FROM edges
   → Files that import changed files need re-parsing too
3. Re-parse only changed + dependent files
4. Store atomically per file
5. Incremental post-processing
```

### Dependent File Discovery

When `payment.py` changes, files that import it need re-parsing too:

```python
_find_dependents(graph, changed_files, max_depth=2, max_files=500)
# BFS on IMPORTS_FROM edges (reverse direction)
# payment.py → find all edges WHERE target LIKE "%payment%"
# → Those source files are dependents (1 hop)
# → Their importers are 2nd-hop dependents
```

## Execution Flows (`flows.py`)

### Entry Point Detection (3 criteria)

1. **No callers** — Function has no incoming CALLS edges
2. **Framework decorator** — `@app.get`, `@router.post`, `@celery.task`, etc.
3. **Conventional name** — `main`, `test_*`, `handle_*`, `on_*`, `process_*`

### Flow Tracing

Forward BFS from entry point, following CALLS edges up to depth 15. Returns ordered call chain.

### Criticality Score

```python
criticality = (
    file_spread * 0.30 +    # number of files touched
    risk_mean * 0.40 +       # average risk of nodes on the flow
    untested_ratio * 0.30    # fraction of untested nodes on the flow
)
```

## God Nodes (`god_nodes.py`)

Top-N most-connected entities by degree (incoming + outgoing edges). Excludes File nodes and CONTAINS edges.

## Visualization (`export_html.py`)

Generates an interactive vis.js HTML file with:
- Node colors by kind (File=blue, Class=green, Function=yellow, Test=red)
- Edge thickness by weight
- Community highlighting
- Zoom, pan, search, hover details
