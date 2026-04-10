# §9–13 Task Sizing & Workflow Flows

← [02-engines.md](./02-engines.md) | Next → [04-integration-mcp.md](./04-integration-mcp.md)

---

## 9. Task Sizing & Workflow Selection

### Sizing algorithm

```python
def size_task(intent: Intent, graph: GraphStore) -> str:
    """Classify task as small/medium/big based on scope analysis."""

    score = 0

    # Files involved
    affected_files = graph.get_impact_radius_files(intent.targets, depth=2)
    if len(affected_files) <= 2:
        score += 0      # small
    elif len(affected_files) <= 8:
        score += 1       # medium
    else:
        score += 2       # big

    # Functions involved
    affected_nodes = graph.get_impact_radius_nodes(intent.targets, depth=2)
    if len(affected_nodes) <= 5:
        score += 0
    elif len(affected_nodes) <= 20:
        score += 1
    else:
        score += 2

    # Community crossing
    communities_touched = set(n.community_id for n in affected_nodes)
    if len(communities_touched) <= 1:
        score += 0
    elif len(communities_touched) <= 3:
        score += 1
    else:
        score += 2

    # Task type complexity
    if intent.task_type in ("question", "debug"):
        score += 0
    elif intent.task_type in ("bug_fix", "feature"):
        score += 1
    elif intent.task_type in ("refactor", "migration", "architecture"):
        score += 2

    # Action scope
    if intent.scope == "single_function":
        score += 0
    elif intent.scope == "module":
        score += 1
    elif intent.scope in ("cross_cutting", "architecture"):
        score += 2

    # Classify
    if score <= 2:
        return "small"
    elif score <= 5:
        return "medium"
    else:
        return "big"
```

### Workflow routing

```
SMALL (score 0–2):
  Single function, 1-2 files, same community, clear target
  → Execute now. No plan needed.
  → locapb sends: context + skills + "go ahead and do it"
  → Network LLM finishes in 1 prompt

MEDIUM (score 3–5):
  Multiple functions, 3-8 files, 2-3 communities, some ambiguity
  → locapb builds step-by-step plan locally (using local LLM or rules)
  → Plan presented to user for confirmation
  → After confirmation: Network LLM executes the plan step by step
  → Each step includes exact context for that step

BIG (score 6+):
  Cross-cutting, 8+ files, 3+ communities, architecture-level
  → locapb builds full implementation plan with:
    - File change list in dependency order
    - Per-file change description
    - Test strategy
    - Risk assessment per step
    - Rollback points
  → User reviews and edits the plan
  → locapb saves plan to skills/plans/
  → Network LLM executes plan one step at a time
  → locapb verifies each step before proceeding
```

---

## 10. Small Task Flow — Execute Now

```
USER: "Fix the null check in processPayment"
         │
    locapb_analyze()
         │
         ▼
┌─ ANALYSIS ──────────────────────────────────────────────────────┐
│ Intent: bug_fix → processPayment                                │
│ Size: SMALL (1 function, 1 file, 0 community crossings)        │
│ Workflow: execute_now                                            │
└─────────────────────────────────────────────────────────────────┘
         │
         ▼
┌─ PAYLOAD TO NETWORK LLM (~800 tokens) ─────────────────────────┐
│                                                                  │
│ ## Task: Fix null check in processPayment                        │
│ ## Size: Small — execute directly                                │
│                                                                  │
│ ### Target                                                       │
│ processPayment (payments/service.py:42–89)                      │
│ Risk: 0.78 | Tests: NONE | Callers: 3                           │
│                                                                  │
│ ### Graph Context                                                │
│ Callers: checkoutHandler (api/checkout.ts:15)                   │
│          retryProcessor (jobs/retry.py:8)                        │
│          webhookReceiver (api/webhook.ts:22)                     │
│ Callees: stripe.charge, sendReceipt, auditLog                   │
│                                                                  │
│ ### Conventions (from CONVENTIONS.md)                             │
│ - Error handling: Result<T> pattern, no bare try/catch           │
│ - Amounts: always integer cents, never float                     │
│ - Null checks: use guard clause at function entry                │
│                                                                  │
│ ### Relevant History                                             │
│ - 2026-04-01: Similar null bug in retryProcessor (fixed with    │
│   early return guard clause)                                     │
│ - 2026-03-28: Missing idempotency key caused duplicate charges  │
│                                                                  │
│ ### Action                                                       │
│ Fix the null check. Also add a test — this function has ZERO    │
│ test coverage. Follow Result<T> pattern.                         │
└──────────────────────────────────────────────────────────────────┘
         │
         ▼
    Network LLM executes. ONE PROMPT. Done.
```

---

## 11. Medium Task Flow — Plan Then Execute

```
USER: "Add refund support to the payment module"
         │
    locapb_analyze()
         │
         ▼
┌─ ANALYSIS ──────────────────────────────────────────────────────┐
│ Intent: feature → payments module (refund)                       │
│ Size: MEDIUM (3 files, 6 functions, 2 communities)              │
│ Workflow: plan_then_execute                                      │
└─────────────────────────────────────────────────────────────────┘
         │
    locapb builds plan locally (rules + local LLM)
         │
         ▼
┌─ PLAN (presented to user for confirmation) ─────────────────────┐
│                                                                  │
│ ## Plan: Add refund support to payments module                   │
│ Generated by locapb | Estimated: 4 steps | Risk: moderate       │
│                                                                  │
│ ### Step 1: Add processRefund function                           │
│ File: payments/service.py (after processPayment, L90)           │
│ Pattern: Mirror processPayment structure with Result<T>          │
│ Dependencies: stripe.refund (need to add to stripe.py)          │
│                                                                  │
│ ### Step 2: Add stripe.refund wrapper                            │
│ File: payments/stripe.py (new function)                          │
│ Pattern: Same retry_with_backoff pattern as stripe.charge        │
│                                                                  │
│ ### Step 3: Add webhook handler for refund events                │
│ File: api/webhook.ts (add case to switch)                        │
│ Note: webhookReceiver already handles charge.succeeded            │
│ Add: charge.refunded → processRefund                             │
│                                                                  │
│ ### Step 4: Add tests                                            │
│ File: tests/test_payments.py (new test functions)                │
│ Cover: processRefund happy path, insufficient balance,           │
│        partial refund, webhook trigger                           │
│                                                                  │
│ ### Risk Notes                                                   │
│ - processPayment callers unaffected (no interface change)        │
│ - Stripe webhook needs new event registration in Stripe dashboard│
│                                                                  │
│ ⚠️  Confirm this plan? [yes / edit / cancel]                     │
└──────────────────────────────────────────────────────────────────┘
         │
    User confirms (or edits)
         │
         ▼
    locapb sends plan + step-by-step context to Network LLM
    Network LLM executes each step with full context
```

---

## 12. Big Task Flow — Full Planning Pipeline

```
USER: "Migrate from MongoDB to PostgreSQL with Prisma"
         │
    locapb_analyze()
         │
         ▼
┌─ ANALYSIS ──────────────────────────────────────────────────────┐
│ Intent: migration → database layer (all modules)                 │
│ Size: BIG (15+ files, 40+ functions, 5 communities)             │
│ Workflow: full_planning                                          │
└─────────────────────────────────────────────────────────────────┘
         │
    locapb builds FULL plan locally
    Uses: graph (all DB-touching nodes) + memory (past DB decisions)
         + local LLM (reasoning about order and risks)
         │
         ▼
┌─ FULL PLAN ─────────────────────────────────────────────────────┐
│                                                                  │
│ ## Migration Plan: MongoDB → PostgreSQL + Prisma                 │
│ Generated by locapb | 12 steps | 3 phases | Risk: HIGH          │
│                                                                  │
│ ### Phase 1: Schema & Infrastructure (steps 1–4)                 │
│ Step 1: Create Prisma schema from existing MongoDB models        │
│   Files: NEW prisma/schema.prisma                                │
│   Based on: models/ directory (8 Mongoose models detected)       │
│   Risk: LOW — additive, no existing code changes                 │
│   Rollback: delete prisma/ directory                             │
│                                                                  │
│ Step 2: Set up dual-write adapter                                │
│   Files: db/adapter.py (new), db/mongo.py (modify)              │
│   Pattern: Adapter pattern — write to both DBs during migration  │
│   Risk: MEDIUM — modifying db layer affects all modules          │
│   Rollback: revert adapter, keep mongo.py original               │
│                                                                  │
│ ... (steps 3–12 with same detail level)                          │
│                                                                  │
│ ### Dependency Order (from graph analysis)                        │
│ db/adapter.py → models/*.py → services/*.py → api/*.ts          │
│ (leaves first, roots last)                                       │
│                                                                  │
│ ### Test Strategy                                                │
│ - Run existing test suite after EACH step                        │
│ - Add integration tests for dual-write in Step 3                 │
│ - Final: run full E2E suite after Step 12                        │
│                                                                  │
│ ### Affected Modules (from graph community analysis)             │
│ - database-layer (direct): 8 files, 15 functions                 │
│ - payments-core (indirect): 3 files call db layer                │
│ - auth-middleware (indirect): 2 files call db layer              │
│ - api-routes (indirect): 12 files call services                  │
│ - jobs-queue (indirect): 4 files call db layer                   │
│                                                                  │
│ ### Estimated Token Cost                                         │
│ Without locapb: ~120,000 tokens (full exploration + rework)      │
│ With locapb:     ~18,000 tokens (guided execution)               │
│                                                                  │
│ Saved to: skills/plans/2026-04-09-mongodb-to-postgres.md         │
│                                                                  │
│ ⚠️  Review and edit this plan before proceeding.                  │
│ When ready, run each step with: locapb_execute_step(plan, step)  │
└──────────────────────────────────────────────────────────────────┘
```

### Plan execution flow (for medium + big)

```python
async def execute_plan_step(plan_id: str, step_number: int) -> StepContext:
    """Provide the network LLM with everything it needs for ONE step."""

    plan = load_plan(plan_id)
    step = plan.steps[step_number]

    # Graph: exact nodes involved in this step
    nodes = graph_store.search_nodes(step.files + step.functions)
    impact = graph_store.get_impact_radius(nodes, depth=1)

    # Memory: relevant decisions for this step
    decisions = memory_store.get_decisions_for_topic(step.topic)

    # Skills: module doc for the target module
    module_doc = load_skill(f"modules/{step.target_module}.md")

    # Previous steps: what was already done (important for context)
    completed = [plan.steps[i].summary for i in range(step_number) if plan.steps[i].completed]

    return StepContext(
        step=step,
        plan_overview=plan.summary,
        completed_steps=completed,
        code_context=format_nodes(nodes, impact),
        decisions=decisions,
        conventions=load_skill("CONVENTIONS.md"),
        module_doc=module_doc,
        test_expectations=step.test_criteria,
        rollback_instructions=step.rollback,
    )
```

---

## 13. Auto-Generated Skill Files — Deep Dive

### Generation pipeline

```
Code Graph (SQLite)  ───┐
                        ├──► Skill Generator ──► skills/*.md
Memory (SQLite)     ───┘        │
                                │
                         Uses local LLM for:
                         • Summarizing module purpose (1 sentence)
                         • Generating convention descriptions
                         • Writing workflow descriptions
                         • Summarizing error patterns
                         (All short tasks — local LLM handles fine)
```

### Regeneration strategy

```
FULL REGENERATION (on locapb build):
  • Delete all skills/*.md
  • Regenerate everything from scratch
  • Takes 5–30 seconds depending on repo size + local LLM speed

INCREMENTAL UPDATE (on locapb update / git commit):
  • Detect which communities changed (via git diff → node mapping)
  • Regenerate only affected module docs
  • Update ARCHITECTURE.md if community structure changed
  • Update RISK-ZONES.md if risk scores changed
  • Update TEST-MAP.md if test coverage changed
  • Takes 1–5 seconds

MEMORY-DRIVEN UPDATE (after every 5 prompts):
  • Update CONVENTIONS.md if new convention decisions were made
  • Update WORKFLOWS.md if new success patterns emerged
  • Update ERROR-PATTERNS.md if new failures were recorded
  • Append to affected module docs with "Recent History" section
  • Takes <1 second (no LLM needed, pure template rendering)
```

### Token budget per skill file

```
ARCHITECTURE.md       — max 800 tokens (overview, not detail)
CONVENTIONS.md        — max 300 tokens (rules are short)
WORKFLOWS.md          — max 400 tokens (step lists)
ERROR-PATTERNS.md     — max 200 tokens (top 5 patterns only)
TEST-MAP.md           — max 200 tokens (coverage summary)
DEPENDENCY-MAP.md     — max 300 tokens (key relationships)
RISK-ZONES.md         — max 200 tokens (top 10 risky nodes)
modules/<name>.md     — max 400 tokens each (per-community)

Total loaded per prompt: 500–1,200 tokens (only relevant ones selected)
```
