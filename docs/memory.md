# Memory Palace (Layer 2)

## Overview

Persistent memory that learns from 6 knowledge sources. Graph-connected for topology-aware retrieval. Auto-invalidates stale knowledge when code changes.

**6 files, 2,609 lines**

```
locapb/memory/
├── store.py        # 1,022 lines — SQLite: documents, decisions, facts, patterns, wiki, plans
├── layers.py       #   253 lines — 4-layer stack (L0-L3), graph-expanded L2, RRF deep search
├── learning.py     #   387 lines — Session learning: git diff → graph map → AI summary → memory
├── extractor.py    #   311 lines — Rule-based: 9 decision signals, 5 entity patterns
├── hierarchy.py    #   186 lines — Wing/Room/Hall assignment, importance scoring, dedup
└── vectors.py      #   212 lines — VectorBackend protocol: FTS5 default, ChromaDB optional
```

## 4-Layer Memory Stack

```
┌─────────────────────────────────────────────────────────────┐
│  L0: Workspace Identity (~80 tokens)  — ALWAYS loaded       │
│  "Python 3.11 | FastAPI | 3-layer | 42 functions"          │
│  Source: identity.md file                                    │
├─────────────────────────────────────────────────────────────┤
│  L1: Active Decisions (~200 tokens) — ALWAYS loaded          │
│  Top decisions by importance × 0.7 + recency × 0.3         │
│  Filtered by intent.decision_categories()                    │
│  Cap: 10 items, 800 characters max                          │
├─────────────────────────────────────────────────────────────┤
│  L2: Task-Relevant Recall (~300 tokens) — Per-prompt         │
│  Graph-expanded keyword search + patterns + recent history  │
│  Filtered by Wing/Room (MemPalace pattern, +34pp recall)    │
├─────────────────────────────────────────────────────────────┤
│  L3: Deep Search (unlimited) — On-demand via MCP tool       │
│  RRF (Reciprocal Rank Fusion) merging FTS5 + vector results│
│  k=60, returns top 15 after dedup                           │
└─────────────────────────────────────────────────────────────┘
```

### L0: Workspace Identity

Auto-loaded from `identity.md` in workspace directory:

```
Memory Protocol:
• store_decision(topic, decision, rationale) — when any design choice is made
• store_fact(subject, predicate, object) — when you learn an objective fact
• After completing a task, call locapb_feedback(outcome)
```

### L1: Active Decisions

Top decisions sorted by `importance × 0.7 + recency × 0.3`. Filtered by intent category mapping:

| Intent | Decision Categories Loaded |
|--------|---------------------------|
| bug_fix | convention, architecture |
| feature | architecture, convention, tool |
| refactor | architecture, convention |
| migration | architecture, tool |
| debug | convention, tool |
| question / general | ALL categories |

### L2: Task-Relevant Recall (Graph-Expanded)

The key bridge between graph and memory. When targets are provided:

```python
# Graph expansion (MemPalace closet-boost pattern):
# If the user asks about "processPayment", L2 also searches for
# "stripe", "charge", "PaymentError" because the graph knows they're connected.

if self._graph and targets and keywords:
    expanded = set(keywords)
    for target in targets[:3]:
        callees = self._graph.get_callees(target)
        for callee in callees[:5]:
            expanded.add(callee.name.lower())
    keywords = list(expanded)
```

Then searches with hierarchical Wing/Room filtering. Falls back to broader search if room-scoped returns empty.

**L2 combines 3 sources:**
1. **Semantic search** — FTS5/vector on expanded keywords, filtered by wing/room
2. **Patterns** — Success patterns for this task_type (effectiveness ≥ 0.5)
3. **Recent history** — Last 3 prompts about the same targets

### L3: Deep Search (RRF)

On-demand via `locapb_memory_search`. Uses Reciprocal Rank Fusion:

```
score(doc) = Σ 1/(k + rank_i)   for each source (FTS5, vector)
```

With k=60 (standard RRF constant), returns top 15 after dedup.

## Schema (memory.db)

### Core Tables

```sql
documents:    id, content, wing, room, hall, source, importance, filed_at, source_file
decisions:    id, topic, category, decision, rationale, status, confidence,
              importance, source_doc, timestamp
facts:        id, subject, predicate, object, valid_from, valid_to,
              confidence, source_doc
patterns:     id, task_type, pattern, wing, room, hit_count, effectiveness
entities:     id, name, kind, code, properties, first_seen, last_seen
```

### Session Tables

```sql
prompts:      id, session_id, task_type, user_input, intent_json,
              files_touched, nodes_involved, outcome, outcome_note,
              tokens_used, plan_id, timestamp
plans:        id, title, task_type, size, status, steps_json,
              total_steps, current_step, timestamp
```

### Wiki & Metadata

```sql
wiki_pages:        slug, namespace, title, content, sources, last_updated, freshness
context_snapshots: id, timestamp, label, data_json, tokens
skill_meta:        file_path, generated_at, trigger, content_hash
```

### FTS5 Indexes

4 FTS5 virtual tables for fast text search:
- `decisions_fts` on topic, decision, rationale
- `facts_fts` on subject, predicate, object
- `documents_fts` on content, wing, room, hall
- `wiki_pages_fts` on title, content, namespace

## Wing/Room/Hall Hierarchy (`hierarchy.py`)

### Concept (from MemPalace)

```
Wing = project scope          "workspace" | "team" | "global"
Room = topic area             "auth" | "database" | "testing" | "api" | "deployment"...
Hall = content type           "decisions" | "facts" | "patterns" | "context"
```

### Room Inference (11 keyword sets)

```python
ROOM_KEYWORDS = {
    "auth":        {"auth", "login", "password", "token", "session", "permission"},
    "database":    {"database", "sql", "migration", "schema", "query", "model"},
    "testing":     {"test", "mock", "fixture", "coverage", "assert", "pytest"},
    "api":         {"api", "endpoint", "route", "request", "response", "middleware"},
    "deployment":  {"deploy", "docker", "ci", "cd", "pipeline", "env", "config"},
    "performance": {"performance", "cache", "optimize", "latency", "memory", "speed"},
    "security":    {"security", "encrypt", "vulnerability", "sanitize", "cors"},
    "frontend":    {"component", "react", "vue", "css", "render", "dom", "template"},
    "billing":     {"payment", "stripe", "billing", "subscription", "charge"},
    "infra":       {"aws", "gcp", "terraform", "kubernetes", "docker", "nginx"},
    "data":        {"etl", "pipeline", "transform", "analytics", "report", "export"},
}
```

### Importance Scoring

```python
importance = base_importance × 0.7 + recency × 0.3

base_importance = keyword_match_density × confidence
recency = max(0, 1 - days_old / 180)  # decays over 6 months
```

### Freshness Badge

| Badge | Meaning | Age |
|-------|---------|-----|
| 🟢 fresh | Recently updated | < 14 days |
| 🟡 aging | Getting stale | 14-60 days |
| 🔴 stale | Likely outdated | > 60 days |

### Duplicate Detection

Before storing a new document, checks similarity against existing docs in the same room:
- Threshold: 0.9 (embedding cosine similarity)
- If duplicate found, update existing instead of creating new

## Learning Pipeline (`learning.py`)

### Session Learning Flow

```
locapb learn (or PostToolUse hook on git commit)
    │
    ▼
1. git diff HEAD~1 --unified=3
    │
    ▼
2. Parse hunks → line ranges per file
    │
    ▼
3. Map changed lines → graph nodes (functions/classes)
    │   Query: SELECT * FROM nodes WHERE file_path=? AND line_start<=? AND line_end>=?
    │
    ▼
4. BFS blast radius (2-hop) on changed nodes
    │   → Find all affected callers/callees
    │
    ▼
5. AI summary (via LLM provider):
    │   Prompt: "Summarize what changed and why"
    │   → If no LLM: rule-based summary from diff context
    │
    ▼
6. Extract decisions + entities + facts
    │   Rule-based (extractor.py): 9 decision patterns + 5 entity patterns
    │
    ▼
7. Store in memory.db:
    ├── Document (with Wing/Room/Hall classification)
    ├── Decisions (with category, confidence, importance)
    ├── Facts (affected_by triples, with valid_from)
    └── Patterns (reinforced/weakened based on outcome)
```

### Auto-Fact Pruning

Facts with predicate `"affected_by"` older than 30 days are automatically expired (valid_to set). This prevents unbounded fact growth.

### Pattern Tracking

| Outcome | Effect |
|---------|--------|
| `success` | effectiveness += 0.1, hit_count += 1 |
| `partial` | hit_count += 1 (no effectiveness change) |
| `failed` | effectiveness -= 0.15, hit_count += 1 |

Patterns below 0.3 effectiveness are no longer surfaced in L2.

## Decision Extraction (`extractor.py`)

### 9 Decision Signal Patterns

```python
DECISION_MARKERS = [
    (r"\buse[d]?\s+(\S+)\s+(?:for|instead|as)", "tool"),
    (r"\bchoose\s+(\S+)\s+over", "architecture"),
    (r"\bswitch(?:ed|ing)?\s+(?:from|to)\s+(\S+)", "migration"),
    (r"\bnaming\s+convention", "convention"),
    (r"\bfollow\s+(\S+)\s+pattern", "convention"),
    (r"\bhandle\s+(\S+)\s+error", "convention"),
    (r"\bconfigur(?:e|ed|ing)\s+(\S+)", "tool"),
    (r"\bset(?:ting)?\s+up\s+(\S+)", "tool"),
    (r"\brefactor(?:ed|ing)?\s+(\S+)", "architecture"),
]
```

### 5 Entity Patterns

```python
ENTITY_PATTERNS = [
    (r"\b([\w-]+)\s+(?:service|api|library|framework|database)\b", "service"),
    (r"\b([\w-]+)\s+(?:function|method|class|module)\b", "code"),
    (r"\b([\w-]+)\s+(?:team|person|engineer)\b", "person"),
    (r"\b([\w-]+\.[\w-]+)\b", "module"),     # dotted paths
    (r"\bhttps?://\S+", "url"),
]
```

## Vector Search (`vectors.py`)

### VectorBackend Protocol

```python
class VectorBackend(Protocol):
    def add(self, documents: list[str], metadatas: list[dict], ids: list[str]) -> None: ...
    def search(self, query: str, filters: dict, top_k: int) -> list[SearchResult]: ...
    def delete(self, ids: list[str]) -> None: ...
```

### Implementations

| Backend | When Used | Storage |
|---------|-----------|---------|
| `FTS5Vectors` | Default (zero deps) | `vectors.db` SQLite |
| `ChromaVectors` | When `chromadb` installed | `vectors/` directory |

FTS5 backend uses 3× over-fetch then post-filters by metadata fields (wing, room, status, community).
