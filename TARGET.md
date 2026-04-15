# locapb — Target & Status

## What locapb does

A local-first MCP server that understands your codebase — code, docs, history — and delivers precise context so AI agents finish in **one prompt** instead of five.

## 6 Knowledge Sources

locapb learns from 6 sources. Each feeds into the graph or memory to build project understanding.

```
┌──────────────────────────────────────────────────────────────┐
│                    KNOWLEDGE SOURCES                         │
│                                                              │
│  1. CODE (locapb build)                                      │
│     Tree-sitter → functions, classes, calls, imports          │
│     → graph.db: 493 nodes, 2953 edges                        │
│     ✅ DONE                                                   │
│                                                              │
│  2. DOCSTRINGS (locapb build)                                │
│     First line of each function's docstring                   │
│     → node.extra: {"docstring": "Process a Stripe charge"}   │
│     ❌ NOT DONE — 214 descriptions (57%) lost                 │
│                                                              │
│  3. PROJECT DOCS (locapb learn --docs)                       │
│     README.md, docs/*.md, CONTRIBUTING.md                    │
│     → memory.db documents: sections stored by topic           │
│     ❌ NOT DONE — 157 KB of knowledge ignored                 │
│                                                              │
│  4. CONVERSATION (every analyze())                           │
│     User says "we use Stripe" → decision extracted            │
│     → memory.db: decisions, facts, entities                   │
│     ✅ DONE                                                   │
│                                                              │
│  5. GIT CHANGES (locapb learn)                               │
│     git diff → line ranges → function-level → blast radius    │
│     → memory.db: session documents, change facts              │
│     ✅ DONE                                                   │
│                                                              │
│  6. COMMIT MESSAGES (locapb learn)                           │
│     git log → parse subject → extract decisions/facts         │
│     → memory.db: why changes were made, ticket refs           │
│     ❌ NOT DONE — decision history invisible                   │
│                                                              │
│  BONUS: COMMUNITY NAMING                                     │
│     Leiden clusters named from directory + function names      │
│     "cluster_7" → "graph-parser"                              │
│     ❌ NOT DONE — names meaningless                            │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

---

## Status: 4 items to implement

### Item 1: Docstring extraction (~20 lines, `parser.py`)

**What:** Extract first line of function/class docstrings into `node.extra`.

**Input:** Tree-sitter AST node for `function_definition` or `class_definition`.

**Logic:**
```
For Python: first child of body that is expression_statement → string
For TS/JS:  first child of body that is comment
For Swift:  first child that is comment
```

**Output:** `node.extra = {"docstring": "Process a Stripe charge for the given cart"}`

**Where it appears:**
- `_format_graph()` in assembler shows: `processPayment — Process a Stripe charge`
- Module skill docs include function descriptions
- GRAPH_REPORT shows top functions with descriptions

**Effect on existing code:** Uses existing `extra` JSON column. No schema change. Assembler reads `node.extra` which already exists but is mostly null.

**Measured:** 214 of 374 functions (57%) have docstrings in this codebase.

---

### Item 2: Project doc ingestion (~60 lines, `learning.py`)

**What:** Read markdown files in the repo → split by section → store as memory documents.

**Input:** `*.md` files in repo root and `docs/` directory.

**Logic:**
```
1. Find all .md files (skip node_modules, .git, etc.)
2. For each file:
   a. Split by "## " headings into sections
   b. For each section:
      - wing = "workspace"
      - room = infer_room(section_content)  # "api", "auth", "database"...
      - hall = "facts"
      - importance = 0.6 (docs are moderately important)
   c. Store as memory document
   d. Run extract_facts() on section content
3. Track file mtime to avoid re-ingesting unchanged docs
```

**Output:** Memory documents searchable via L2/L3. Example:
```
wing=workspace, room=api, hall=facts
content="## API Endpoints\nPOST /payments — Create a charge via Stripe..."
```

**Where it appears:**
- L2 search: asking about "payment API" finds this doc section
- L3 deep search: full text search across all docs
- Brain Router: assembles relevant doc sections into context

**CLI:** `locapb learn --docs` or automatic on first `locapb build`.

**Measured:** 157 KB of markdown in this repo, 10 files. Would produce ~40 memory documents.

---

### Item 3: Commit message ingestion (~40 lines, `learning.py`)

**What:** Read git log → extract decisions and facts from commit messages.

**Input:** `git log --format="%H|%s|%b" -50` (last 50 commits).

**Logic:**
```
1. Parse each commit: hash, subject, body
2. Run extract_decisions() on subject + body
3. Run extract_facts() on subject + body
4. Store extracted items with wing="workspace", hall="history"
5. Track last-processed commit hash to avoid re-processing
```

**Output:** Decisions like `"Enhance graph + memory correctly"` stored as history.

**Where it appears:**
- L2 search: asking about recent changes finds commit context
- WORKFLOWS.md: commit patterns feed into success/failure tracking

**CLI:** Runs automatically in `locapb learn`.

---

### Item 4: Community naming (~30 lines, `communities.py`)

**What:** Name communities from their dominant directory + top function names.

**Input:** List of member nodes per community.

**Logic:**
```python
def _name_community(graph, community_id):
    members = graph.conn.execute(
        "SELECT file_path, name FROM nodes WHERE community_id = ?", (community_id,)
    ).fetchall()
    
    # Dominant directory
    dirs = Counter(Path(m["file_path"]).parts[0] for m in members if "/" in m["file_path"])
    top_dir = dirs.most_common(1)[0][0] if dirs else "root"
    
    # Top function names (exclude __init__, close, etc.)
    funcs = [m["name"] for m in members if m["name"] not in ("__init__", "close", "get")]
    top_func = funcs[0] if funcs else ""
    
    return f"{top_dir}/{top_func}" if top_func else top_dir
```

**Output:** Community name changes from `cluster_7` to `graph/parser` or `memory/learning`.

**Where it appears:**
- ARCHITECTURE.md: "graph/parser (22 nodes, cohesion 0.72)"
- GRAPH_REPORT.md: community section with meaningful names
- HTML graph: legend shows "graph/parser" not "cluster_7"
- Module skill docs: `modules/graph-parser.md` not `modules/cluster_7.md`
- MCP tools: `locapb_graph_community` returns named communities

---

## Score

| Knowledge Source | Status | Impact |
|-----------------|--------|--------|
| Code structure | ✅ DONE | 493 nodes, 2,953 edges |
| Docstrings | ❌ IMPLEMENTING | 214 descriptions to extract |
| Project docs | ❌ IMPLEMENTING | 157 KB to ingest |
| Conversation | ✅ DONE | Auto-extract decisions/facts |
| Git changes | ✅ DONE | Line-range precision |
| Commit messages | ❌ IMPLEMENTING | History context |
| Community naming | ❌ IMPLEMENTING | Meaningful cluster names |

**After implementing: locapb reads ALL knowledge in a project, not just code structure.**
