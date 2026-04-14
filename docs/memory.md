# Memory Palace (Layer 2)

Persistent workspace memory that learns from every session. The most important feature — makes next session start with context instead of re-reading code.

## 4-Layer Memory Stack

```
┌──────────────────────────────────────────────────┐
│  L0 — IDENTITY + PROTOCOL          ~80 tokens    │
│  Always loaded. Project name, stack, team.        │
│  Includes Memory Protocol (teaches LLM how to    │
│  use memory tools).                               │
├──────────────────────────────────────────────────┤
│  L1 — ACTIVE DECISIONS              ~200 tokens   │
│  Always loaded. Top decisions ranked by:          │
│    importance × 0.7 + recency × 0.3              │
│  Hard-capped: 15 items, 3200 chars (~800 max).   │
├──────────────────────────────────────────────────┤
│  L2 — TASK-RELEVANT RECALL          ~300 tokens   │
│  Per-prompt. Graph-expanded keywords:             │
│  Callees of target functions added to search.     │
│  Wing + Room filter (+34pp recall).               │
│  Fallback: wing-only if room returns nothing.     │
│  Includes: patterns + recent history.             │
├──────────────────────────────────────────────────┤
│  L3 — DEEP SEARCH                   unlimited     │
│  On-demand via locapb_memory_search tool.         │
│  RRF fusion: FTS5 + vector merged by reciprocal  │
│  rank (k=60). Single ranked result list.          │
└──────────────────────────────────────────────────┘

Wake-up cost: L0 + L1 = ~280 tokens. Leaves 95%+ of context free.
```

## Wing/Room/Hall Hierarchy

Every memory item gets hierarchical metadata for scoped retrieval:

```
Wing  →  namespace:    "workspace" | "person_alice"
  └─ Hall  →  type:    "decisions" | "facts" | "patterns" | "history"
       └─ Room  →  topic: "payments" | "auth" | "database" | "deploy"
```

Room inference is automatic from content keywords:

| Room | Trigger keywords |
|------|-----------------|
| `auth` | auth, login, session, token, permission, oauth |
| `payments` | payment, charge, refund, billing, stripe |
| `database` | database, sql, migration, schema, query |
| `api` | api, endpoint, route, handler, request |
| `testing` | test, mock, fixture, assert, coverage |
| `deploy` | deploy, ci, cd, pipeline, docker |
| `error-handling` | error, exception, catch, throw, retry |

**Retrieval improvement** (from MemPalace benchmarks):
- Unfiltered: 60.9% recall
- Wing only: 73.1% (+12pp)
- Wing + Room: **94.8% (+34pp)**

## Importance Scoring

L1 decisions are ranked by: `importance × 0.7 + recency × 0.3`

| Item type | Base importance |
|-----------|----------------|
| Architecture decision | 0.86 |
| Convention decision | 0.72 |
| Fact | 0.50 |
| Pattern | 0.42 |

High-importance items persist even when old. Low-importance items fade naturally.

## Session Learning Loop

The critical path. After code changes:

```
git diff → changed files (17)
    │
    ▼
Graph lookup → changed functions (197) → BFS → affected functions (97)
    │
    ▼
Local AI (Ollama, optional) → business impact summary
    │
    ▼
Memory writes:
  ├── 1 session document (summary)
  ├── 10 "was_modified_in" facts (capped, top by risk)
  ├── 15 "affected_by_change_to" facts (capped, top-5 × top-3)
  └── Graph: incremental re-parse + re-resolve
```

**Fact pruning:** `affected_by_change_to` facts auto-expire after 30 days. Each session stores max 25 facts (not N×M explosion).

## Temporal Knowledge Graph

Facts have validity windows:

```python
memory.store_fact("auth", "uses", "session cookies")
memory.store_fact_with_invalidation("auth", "uses", "JWT tokens")
# → old fact auto-invalidated, new fact is current

memory.query_facts_as_of("auth", as_of="2026-03-20")
# → returns what was true on March 20

memory.get_fact_timeline("auth")
# → [("session cookies", ended), ("JWT tokens", current)]
```

## Documents (Palace Drawers)

Verbatim content stored with Wing/Room/Hall metadata:

```python
memory.store_document(
    content="auth migration: switched from cookies to JWT",
    wing="workspace", room="auth", hall="history",
    importance=0.8
)

# Hierarchical retrieval (+34pp recall)
memory.get_documents(wing="workspace", room="auth")
memory.search_documents("JWT", wing="workspace")
```

## Auto-Extraction

After every `analyze()` call, post-prompt learning extracts from natural language:

| Signal | Confidence | Example |
|--------|-----------|---------|
| "decided to" / "chose" / "opted" | 0.9 | "We decided to use guard clauses" |
| "always" / "never" / "must" | 0.85 | "Always use Result<T> pattern" |
| "from now on" | 0.9 | "From now on use snake_case" |
| "convention is" / "standard is" | 0.8 | "Convention is integer cents" |

Duplicate detection: >90% similar content in same Wing/Room is skipped.

## Wiki Pages

Schema-ready for session wiki synthesis:

```python
memory.upsert_wiki_page("auth-guide", "concepts", "Auth Guide", content)
memory.search_wiki("JWT")  # FTS5 search
# Freshness: green (≤14d), yellow (≤60d), red (>60d)
```
