# Brain Router (Layer 5)

## Overview

Orchestrates all 4 layers. Single entry point: `analyze()`. Target: <500ms warm.

**8 files, 1,541 lines**

```
locapb/brain/
├── router.py           # 173 lines — 6-step pipeline + 7 workflow templates
├── intent.py           # 179 lines — Rule-based: 8 task types, 6 actions, 4 scopes
├── sizer.py            #  73 lines — 5-factor scoring → small/medium/big
├── assembler.py        # 207 lines — Token-budgeted assembly (2,000 cap) + compact graph format
├── skill_selector.py   # 101 lines — Context-scoped skill loading
├── planner.py          # 211 lines — Graph-based step-by-step plans
├── post_prompt.py      # 206 lines — Auto-extract decisions/facts after every analyze()
└── skill_suggester.py  # 374 lines — Match repo → 195 claude-skills (keyword + LLM)
```

## analyze() Pipeline

```
User prompt: "Fix the payment retry bug in processPayment"
    │
    ▼
Step 1: INTENT (~5ms)
    │  classify_intent(task, files_hint, graph)
    │  → task_type: "bug_fix"
    │  → action: "fix"
    │  → scope: "single_function"
    │  → targets: ["payments/service.py::PaymentService.processPayment"]
    │  → keywords: ["payment", "retry", "processPayment"]
    │  → confidence: 0.85
    │
    ▼
Step 2: SIZE (~2ms)
    │  size_task(intent, graph)
    │  → "small" (≤2 files, single function scope)
    │
    ▼
Step 3: GRAPH CONTEXT (~10ms)
    │  graph.get_impact_radius(targets, depth=1)
    │  → seeds: [processPayment]
    │  → forward: [stripe.charge, paymentRepo.save, ...]
    │  → backward: [POST /api/payment, retryJob.execute, ...]
    │
    ▼
Step 4: MEMORY CONTEXT (~15ms)
    │  memory_stack.gather(categories, keywords, targets, wing, room)
    │  → L0: "Python 3.11 | FastAPI | 42 functions" (80 tokens)
    │  → L1: "[convention] Retry max 3 attempts with exp backoff" (200 tokens)
    │  → L2: "Similar fix 2 weeks ago: charge idempotency key" (300 tokens)
    │        (Graph-expanded: also searched "stripe", "charge", "PaymentError")
    │
    ▼
Step 5: SKILLS (~3ms)
    │  select_skills(intent, skills_dir, token_budget=500)
    │  → CONVENTIONS.md (always loaded)
    │  → modules/billing.md (matched by community)
    │  → ERROR-PATTERNS.md (loaded for bug_fix)
    │
    ▼
Step 6: ASSEMBLE (~5ms)
    │  assemble_payload(intent, size, impact, memory_ctx, skills, total_budget=2000)
    │  → Priority ordering: intent > graph > memory > skills
    │  → Token allocation: intent 80t → graph 400t → memory 400t → skills 300t
    │  → Large blast radius? Use compact graph format (~30t/function)
    │
    ▼
AnalysisResult (~320-800 tokens total)
    │
    ▼
Step 7: POST-PROMPT LEARNING (async)
    │  post_prompt_learning(task, memory, graph, vectors)
    │  → Extract decisions from user prompt
    │  → Extract entities from user prompt
    │  → Store in memory.db
```

## Intent Classification (`intent.py`)

### 8 Task Types

| Type | Triggers |
|------|----------|
| `bug_fix` | fix, bug, error, crash, broken, wrong |
| `feature` | add, create, implement, build, new |
| `refactor` | refactor, clean, simplify, extract, move |
| `migration` | migrate, upgrade, convert, switch, replace |
| `question` | how, what, where, why, explain, understand |
| `debug` | debug, trace, log, investigate, inspect |
| `architecture` | architecture, design, pattern, structure |
| `general` | (fallback) |

### 6 Actions

| Action | Triggers |
|--------|----------|
| `fix` | fix, repair, patch, resolve, handle |
| `add` | add, create, implement, introduce, build |
| `remove` | remove, delete, drop, deprecate |
| `change` | change, update, modify, refactor, rename |
| `understand` | explain, describe, show, list, find |
| `investigate` | debug, trace, check, verify, inspect |

### 4 Scopes

| Scope | Condition |
|-------|-----------|
| `single_function` | 1 target, no cross-community edges |
| `module` | Targets in same community |
| `cross_cutting` | Targets in 2+ communities |
| `architecture` | No specific targets, or task_type=architecture |

### Target Resolution

1. Parse function/file names from task text
2. FTS5 search in graph.db for matching nodes
3. If targets found → extract their community IDs → scope inference

## Task Sizing (`sizer.py`)

5-factor scoring → small (≤2) / medium (3-5) / big (6+):

| Factor | Weight | Source |
|--------|--------|--------|
| Files affected | 1.0 | Count of unique files in blast radius |
| Scope | 1.0 | single_function=1, module=3, cross_cutting=5 |
| Test coverage | 0.5 | 0 if all tested, 2 if untested |
| Risk | 0.5 | Max risk_score of targets |
| Community spread | 0.5 | Number of communities touched |

## Token-Budgeted Assembly (`assembler.py`)

Assembles the final context payload within a 2,000 token budget:

```
Priority ordering (highest to lowest):
1. Intent summary (80 tokens) — always included
2. Graph context (800 tokens max) — blast radius
3. Memory context (500 tokens max) — L0 + L1 + L2
4. Skills (500 tokens max) — CONVENTIONS + module docs
5. Workflow suggestion — template for task_type
```

### Three Graph Formats

| Format | When Used | Tokens |
|--------|-----------|--------|
| **Standard** | <10 nodes in blast radius | ~800 (full details) |
| **Compact** | >10 nodes in blast radius | ~300 (AAAK-style: `module\|func(params)→ret\|!!!`) |
| **Minimal** | detail_level="minimal" | ~100 (top 5 per direction, names only) |

### Compact Format Example

```
## Code Context (compact)
payment|processPayment(order_id,amount)→PaymentResult|!!!!
payment|retryCharge(charge_id)→bool|!!!
stripe|createCharge(amount,currency)→Charge|!!
```

## Workflow Templates (`router.py`)

7 named workflows guide the LLM through multi-tool sequences:

| Template | Steps |
|----------|-------|
| `bug_fix` | analyze → read source → apply fix → add tests → feedback |
| `feature` | plan → review steps → execute each → feedback |
| `refactor` | analyze → review blast radius → refactor callees first → verify callers → feedback |
| `debug` | analyze → memory search → trace flow → feedback |
| `review` | analyze → check risk → check god nodes → report |
| `question` | analyze → use graph + memory to answer → reference skills |
| `deploy` | analyze → check risk zones → review recent changes → feedback |

## Planner (`planner.py`)

For medium/big tasks, generates a step-by-step execution plan:

```
1. Classify intent + identify all targets
2. BFS blast radius for each target
3. Topological sort: dependencies before dependents
4. Group into steps by community
5. Each step: file list + functions + risk + test coverage
6. Store plan in memory.db plans table
```

Plans support incremental execution via `locapb_execute_step`.

## Post-Prompt Learning (`post_prompt.py`)

Automatically extracts knowledge from every `analyze()` call:

1. Extract decisions from user prompt (9 signal patterns)
2. Extract entities from user prompt (5 entity patterns)
3. Store prompt record (user_input, intent, targets, tokens_used)
4. If prompt mentions a known target → store "affected_by" fact

This runs automatically — the user never needs to explicitly teach the system.

## Skill Selector (`skill_selector.py`)

Loads only relevant skills based on intent scope:

| Intent Condition | Skills Loaded |
|-----------------|---------------|
| Always | CONVENTIONS.md |
| task_type = bug_fix/debug | ERROR-PATTERNS.md |
| scope = cross_cutting/architecture | ARCHITECTURE.md |
| scope = single_function/module | modules/<target-cluster>.md |
| task_type = refactor/migration | RISK-ZONES.md |
| task_type = feature + tests | TEST-MAP.md |

Total per prompt: 300–600 tokens (within 500-token budget).

## Skill Suggester (`skill_suggester.py`)

Matches the current repo against the claude-skills catalog (195 skills):

```
1. Build repo profile: languages, frameworks, file patterns
2. Score each skill against repo profile:
   - Language overlap (40%)
   - Framework keyword match (30%)
   - Filename pattern match (30%)
3. Optional: LLM re-ranking via Ollama for top 20
4. Return top matches with confidence scores
```
