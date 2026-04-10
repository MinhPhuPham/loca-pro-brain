# §16–19 System Design

← [04-integration-mcp.md](./04-integration-mcp.md) | Next → [06-delivery.md](./06-delivery.md)

---

## 16. LLM Provider Layer

### Role of each provider tier

```
TIER 1 — LOCAL (free, private, fast for simple tasks)
  ┌─────────────────────────────────────────────────────────────┐
  │ Ollama / LM Studio                                          │
  │ Model: llama3.2:3b or similar (~3B params)                  │
  │                                                             │
  │ Used for:                                                   │
  │ • Intent classification ("is this a bug fix or feature?")   │
  │ • Decision extraction ("did the LLM output say 'decided'?") │
  │ • Module summarization (1-sentence purpose of a module)     │
  │ • Plan step descriptions (short, structured)                │
  │ • Convention pattern descriptions                           │
  │                                                             │
  │ NOT used for: complex reasoning, code generation            │
  │ Cost: $0 | Latency: 100–500ms | Privacy: 100% local        │
  └─────────────────────────────────────────────────────────────┘

TIER 2 — CHEAP HOSTED (for tasks local model struggles with)
  ┌─────────────────────────────────────────────────────────────┐
  │ OpenRouter → Claude Haiku / Gemini Flash / Llama 70B        │
  │                                                             │
  │ Used for:                                                   │
  │ • Complex plan generation (big tasks, many dependencies)    │
  │ • Ambiguous intent classification                           │
  │ • Cross-cutting risk analysis                               │
  │ • Skill file generation when local model quality is low     │
  │                                                             │
  │ Cost: ~$0.001–0.01/call | Latency: 500–2000ms              │
  └─────────────────────────────────────────────────────────────┘

TIER 3 — NETWORK LLM (the actual agent — NOT managed by locapb)
  ┌─────────────────────────────────────────────────────────────┐
  │ Claude Code / Codex / Cursor / GPT / Gemini                 │
  │                                                             │
  │ locapb does NOT call this. The AGENT calls locapb.          │
  │ locapb's job is to PREPARE context so this tier works fast. │
  │                                                             │
  │ Cost: user's existing subscription / API key                │
  └─────────────────────────────────────────────────────────────┘
```

### Provider config

```toml
# ~/.locapb/config.toml

[brain]
# Which tier to use for locapb's internal reasoning
local_model = "ollama"              # or "lm_studio"
fallback_model = "openrouter"       # when local fails or is unavailable
planning_model = "openrouter"       # for medium/big task plans (higher quality)

[providers.ollama]
enabled = true
base_url = "http://localhost:11434"
model = "llama3.2:3b"
timeout_ms = 5000

[providers.lm_studio]
enabled = false
base_url = "http://localhost:1234"

[providers.openrouter]
enabled = true
api_key_env = "OPENROUTER_API_KEY"
model_fast = "anthropic/claude-3-haiku"         # for classification
model_smart = "anthropic/claude-sonnet-4"       # for complex plans
max_cost_per_prompt = 0.01                       # safety cap
```

---

## 17. Workspace Model

```
~/.locapb/
├── config.toml                     # Global config
├── workspaces/
│   └── <repo-hash>/
│       ├── config.toml             # Workspace overrides
│       ├── identity.md             # L0: project name, stack, team
│       ├── graph.db                # Code graph (SQLite)
│       ├── memory.db               # Workspace memory (SQLite)
│       ├── vectors/                # ChromaDB persistent storage
│       ├── cache/                  # Parse cache (SHA-256)
│       ├── skills/                 # Auto-generated skill files ← NEW
│       │   ├── ARCHITECTURE.md
│       │   ├── CONVENTIONS.md
│       │   ├── WORKFLOWS.md
│       │   ├── ERROR-PATTERNS.md
│       │   ├── TEST-MAP.md
│       │   ├── DEPENDENCY-MAP.md
│       │   ├── RISK-ZONES.md
│       │   ├── modules/
│       │   │   ├── payments-core.md
│       │   │   ├── auth-middleware.md
│       │   │   └── ...
│       │   ├── entities/
│       │   │   ├── team.md
│       │   │   └── services.md
│       │   └── plans/              # Saved execution plans ← NEW
│       │       ├── 2026-04-09-refund-feature.md
│       │       └── 2026-04-05-db-migration.md
│       └── snapshots/
└── global_memory.db                # Cross-workspace (optional)
```

---

## 18. Post-Prompt Learning Loop

After every prompt, locapb runs a **learning pass** — this is what makes the tool get smarter over time.

### Automatic (no user action needed)

```
AFTER EACH PROMPT:
  │
  ├── Log prompt + metadata → prompts table
  │     (user_input, intent, files_hint, timestamp, session_id)
  │
  ├── After network LLM responds:
  │     ├── Detect files changed (git diff)
  │     ├── Map changed files → graph nodes → nodes_involved
  │     ├── Extract decisions (keyword rules + optional local LLM)
  │     ├── Extract entities (NER rules + graph matching)
  │     ├── Extract facts (subject-predicate-object)
  │     └── Detect outcome signals (success/failure keywords)
  │
  ├── Update patterns table:
  │     ├── Success → reinforce pattern (effectiveness +0.1)
  │     └── Failure → weaken pattern (effectiveness -0.15)
  │
  ├── Check skill regeneration trigger:
  │     ├── New decision stored? → update CONVENTIONS.md
  │     ├── New error pattern? → update ERROR-PATTERNS.md
  │     ├── 5 prompts since last regen? → update affected module docs
  │     └── Community structure changed? → update ARCHITECTURE.md
  │
  └── If plan was active:
        ├── Mark completed step
        ├── Pre-load context for next step
        └── If all steps done → archive plan to skills/plans/
```

### Explicit (user or agent calls)

```
locapb_feedback("success")           → logs positive outcome, reinforces pattern
locapb_feedback("failed", "broke tests") → logs failure + reason, weakens pattern, adds to ERROR-PATTERNS
locapb_remember("always use Zod for API validation") → stores as active decision
locapb_forget("use MongoDB")         → marks old decision as superseded
```

---

## 19. Data Model

### Code Graph (`graph.db`)

```sql
CREATE TABLE nodes (
    id              INTEGER PRIMARY KEY,
    qualified_name  TEXT UNIQUE NOT NULL,
    kind            TEXT NOT NULL,        -- File|Class|Function|Test|Type
    name            TEXT NOT NULL,
    file_path       TEXT NOT NULL,
    line_start      INTEGER,
    line_end        INTEGER,
    file_hash       TEXT,
    params          TEXT,
    return_type     TEXT,
    modifiers       TEXT,
    community_id    INTEGER,
    risk_score      REAL DEFAULT 0.0,
    extra           TEXT,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE edges (
    id                INTEGER PRIMARY KEY,
    source_qualified  TEXT NOT NULL,
    target_qualified  TEXT NOT NULL,
    kind              TEXT NOT NULL,
    line              INTEGER,
    weight            REAL DEFAULT 1.0,
    UNIQUE(source_qualified, target_qualified, kind)
);

CREATE TABLE flows (
    id          INTEGER PRIMARY KEY,
    name        TEXT,
    entry_point TEXT NOT NULL,
    criticality REAL DEFAULT 0.0,
    node_chain  TEXT
);

CREATE TABLE communities (
    id       INTEGER PRIMARY KEY,
    name     TEXT,
    label    TEXT,
    cohesion REAL DEFAULT 0.0
);

CREATE TABLE file_meta (
    file_path TEXT PRIMARY KEY,
    hash      TEXT NOT NULL,
    parsed_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

### Workspace Memory (`memory.db`)

```sql
CREATE TABLE prompts (
    id              INTEGER PRIMARY KEY,
    timestamp       TEXT NOT NULL,
    session_id      TEXT,
    task_type       TEXT,
    user_input      TEXT NOT NULL,
    intent_json     TEXT,
    files_touched   TEXT,             -- JSON array
    nodes_involved  TEXT,             -- JSON array
    outcome         TEXT DEFAULT 'pending',
    outcome_note    TEXT,
    tokens_used     INTEGER,
    plan_id         TEXT              -- FK to plans if part of a plan
);

CREATE TABLE decisions (
    id            INTEGER PRIMARY KEY,
    timestamp     TEXT NOT NULL,
    topic         TEXT NOT NULL,
    category      TEXT DEFAULT 'general', -- architecture|convention|tool|process
    decision      TEXT NOT NULL,
    rationale     TEXT,
    status        TEXT DEFAULT 'active',
    superseded_by INTEGER,
    source_prompt INTEGER
);

CREATE TABLE entities (
    id         INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL,
    kind       TEXT NOT NULL,
    properties TEXT,
    first_seen TEXT,
    last_seen  TEXT
);

CREATE TABLE facts (
    id            INTEGER PRIMARY KEY,
    subject       TEXT NOT NULL,
    predicate     TEXT NOT NULL,
    object        TEXT NOT NULL,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    confidence    REAL DEFAULT 1.0,
    source_prompt INTEGER
);

CREATE TABLE patterns (
    id            INTEGER PRIMARY KEY,
    task_type     TEXT NOT NULL,
    pattern       TEXT NOT NULL,
    hit_count     INTEGER DEFAULT 1,
    last_used     TEXT,
    effectiveness REAL DEFAULT 0.5
);

CREATE TABLE plans (
    id          TEXT PRIMARY KEY,       -- UUID
    timestamp   TEXT NOT NULL,
    title       TEXT NOT NULL,
    task_type   TEXT,
    size        TEXT,                    -- medium|big
    status      TEXT DEFAULT 'active',  -- active|completed|cancelled
    steps_json  TEXT NOT NULL,           -- JSON array of steps
    total_steps INTEGER,
    current_step INTEGER DEFAULT 0
);

CREATE TABLE context_snapshots (
    id        INTEGER PRIMARY KEY,
    timestamp TEXT NOT NULL,
    label     TEXT,
    data_json TEXT NOT NULL,
    tokens    INTEGER
);

CREATE TABLE skill_meta (
    file_path    TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    trigger      TEXT,                  -- build|update|memory|manual
    hash         TEXT                   -- content hash for change detection
);
```
