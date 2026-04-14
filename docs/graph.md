# Code Graph (Layer 1)

The code graph maps every function, class, and test in your codebase, with their relationships.

## Parse Pipeline

```
Source files → Tree-sitter AST → NodeInfo + EdgeInfo → SQLite graph.db
                                                        ↓
                                               Resolver (cross-file)
                                                        ↓
                                               Communities (Leiden)
                                                        ↓
                                               Risk scoring (5-factor)
                                                        ↓
                                               Flow detection
```

## Nodes

5 kinds: `File`, `Class`, `Function`, `Test`, `Type`

Each node stores: qualified_name, line range, params, return type, modifiers, community_id, risk_score, confidence level.

## Edges

12 kinds total — 7 structural (with weights for community detection) + 5 side-effect:

**Structural edges** (used in BFS and clustering):

| Edge | Weight | Example |
|------|--------|---------|
| `CALLS` | 1.0 | `processPayment` calls `stripe.charge` |
| `INHERITS` | 0.8 | `Admin` inherits `User` |
| `IMPLEMENTS` | 0.7 | `AuthService` implements `IAuth` |
| `DEPENDS_ON` | 0.6 | module dependency |
| `IMPORTS_FROM` | 0.5 | `from utils import validate` |
| `TESTED_BY` | 0.4 | `test_payment` tests `processPayment` |
| `CONTAINS` | 0.3 | file contains class contains method |

**Side-effect edges** (answer "what does this function DO?"):

| Edge | Detected by | Example |
|------|------------|---------|
| `WRITES_DB` | `session.commit`, `.save()`, `.execute()` | `processPayment` writes DB via `session.commit` |
| `CALLS_EXTERNAL` | `httpx.`, `requests.`, `fetch(` | `_try_ollama` calls external via `httpx.AsyncClient` |
| `RAISES` | `raise ` | `validate` raises `ValueError` |
| `EMITS_EVENT` | `emit(`, `publish(`, `dispatch(` | `process` emits `payment.completed` |
| `WRITES_FILE` | `.write(`, `open(` | `export` writes file via `path.write_text` |

Side-effect edges are NOT used in BFS or clustering — they're informational, answering "what side effects does this function have?" Measured: 123 side-effect edges (116 WRITES_DB + 7 CALLS_EXTERNAL).

## Cross-File Call Resolver

After parsing, most CALLS edges point to unresolved names (e.g., `send_notification` instead of `utils.py::send_notification`). The resolver fixes this:

```
Algorithm:
1. Find all CALLS edges where target NOT IN known nodes
2. For each: extract short name → FTS5 search → score candidates
3. Scoring: same-file=1.0, imported-module=0.8, same-community=0.5
4. Result: EXTRACTED (confident), INFERRED (likely), AMBIGUOUS (uncertain)
```

Measured: 501 resolved + 35 inferred from 1,569 unresolved edges.

## BFS Blast Radius

Recursive CTE query — given a target function, finds all callers and callees within N hops:

```sql
WITH RECURSIVE bfs(qn, depth) AS (
    SELECT target_qualified, 1 FROM edges WHERE source_qualified IN (seeds)
    UNION
    SELECT e.target_qualified, bfs.depth + 1
    FROM edges e JOIN bfs ON e.source_qualified = bfs.qn
    WHERE bfs.depth < max_depth
)
```

Performance: **1.6ms** on 448-node graph, depth=2.

`detail_level="minimal"` caps to top-5 per direction for token savings.

## Risk Scoring

5-factor formula, 0.0–1.0 per node:

| Factor | Weight | How |
|--------|--------|-----|
| Test coverage gap | 0.25 | No TESTED_BY edge = high risk |
| Caller count | 0.25 | More callers = higher blast radius |
| Security sensitivity | 0.15 | Name matches: auth, token, payment, secret, sql |
| Flow participation | 0.15 | Part of critical execution flow |
| Community crossing | 0.20 | Called from other communities |

## Community Detection

Priority: Leiden (igraph) → file-based fallback.

- Uses weighted edges (CALLS=1.0 through CONTAINS=0.3)
- Communities >50 nodes get recursive second-pass split
- File-based fallback groups by top-level directory

## Flow Detection

Entry points detected by:
1. No incoming CALLS edges (true root)
2. Framework decorators: `@app.get`, `@router.post`, `@celery.task`
3. Conventional names: `main`, `handler`, `test_*`

Criticality = file_spread × 0.3 + risk × 0.4 + untested_ratio × 0.3

## God Nodes

Top-N most-connected entities (excluding File nodes and CONTAINS-only stubs). Seeds for ARCHITECTURE.md generation.

## Interactive Graph Visualization

`locapb visualize` generates an interactive HTML visualization using vis.js:

- **Force-directed layout** with ForceAtlas2 physics (stabilizes then freezes)
- **Node shape by kind**: dot (Function), diamond (Class), triangle (Test), star (Type)
- **Node size by degree**: highly connected entities appear larger
- **Color by community**: each cluster has a distinct color from a 15-color palette
- **Edge styling**: solid = EXTRACTED, dashed = INFERRED/AMBIGUOUS
- **Sidebar**: search box, node info panel (risk badge, callers/callees), community legend with toggle filter
- **Max nodes**: 5,000 (performance cap)

Generated via `locapb/graph/export_html.py` (331 lines).

## Languages

| Phase | Languages |
|-------|-----------|
| Core | Python, TypeScript, JavaScript |
| Extended | Go, Rust, Java, C#, Ruby, PHP, Swift, Kotlin |

Each language has a `LanguageConfig` in `graph/languages/`. The parser dispatches on file extension.

Core languages (Python, TypeScript, JavaScript) are always registered. Extended languages are auto-registered via try/except — if the Tree-sitter grammar is not installed, they are silently skipped.
