# Brain Router (Layer 5)

The orchestrator. Every prompt flows through `analyze()`.

## The Pipeline

```python
analyze("fix null check in processPayment")
    │
    ├── 1. INTENT    classify_intent()     → bug_fix, processPayment, single_function
    ├── 2. SIZE      size_task()           → small (score 2)
    ├── 3. GRAPH     get_impact_radius()   → 35 affected nodes
    ├── 4. MEMORY    gather(L0+L1+L2)      → identity + decisions + patterns
    ├── 5. SKILLS    select_skills()       → CONVENTIONS.md + module doc
    ├── 6. ASSEMBLE  assemble_payload()    → ~320 tokens, within 2,000 budget
    │
    ├── +  WORKFLOW  suggested_workflow     → step-by-step guide for agent
    └── +  LEARN     post_prompt_learning()→ extract decisions/facts from text
```

## Intent Classification

Rule-based, no LLM needed. 7 regex-matched types + `general` default:

| Type | Trigger words |
|------|--------------|
| `bug_fix` | fix, bug, error, broken, crash, fail, wrong, incorrect, null |
| `feature` | add, create, implement, build, new, introduce, support |
| `refactor` | refactor, clean, restructure, reorganize, simplify, extract |
| `migration` | migrate, upgrade, convert, switch, replace |
| `question` | how, what, where, why, explain, understand, describe |
| `debug` | debug, trace, investigate, log, profile |
| `architecture` | architect, design, structure, pattern, modularize |
| `general` | (fallback when no patterns match) |

> **Note:** `review` and `deploy` exist only as workflow templates (step-by-step prompts), not as classifiable task types.

Also detects: action (fix/add/remove/change/understand/investigate), scope (single_function/module/cross_cutting/architecture), confidence (0-1).

## Task Sizing

Score from 5 factors:

| Factor | 0 | 1 | 2 |
|--------|---|---|---|
| Files affected | ≤2 | ≤8 | >8 |
| Functions affected | ≤5 | ≤20 | >20 |
| Community crossing | ≤1 | ≤3 | >3 |
| Task type | question/debug | bug_fix/feature | refactor/migration |
| Scope | single_function | module | cross_cutting |

Result: 0-2 = **small**, 3-5 = **medium**, 6+ = **big**

## Workflow Templates

Pre-built step-by-step guides injected into the response:

```
bug_fix:
  1. Call locapb_analyze(task)
  2. Read target function source and callers from graph context
  3. Apply fix following conventions from skills
  4. Add/update tests (check locapb's test gap warnings)
  5. Call locapb_feedback(outcome='success|failure')

feature:
  1. Call locapb_plan(task)
  2. Review generated plan steps
  3. Execute each step with locapb_execute_step
  4. Call locapb_feedback after completion
```

Also available: refactor, debug, review, question, deploy workflows.

## Context Assembly

Priority-ordered, token-budgeted (2,000 total):

| Priority | Section | ~Tokens |
|----------|---------|---------|
| 1 | Intent summary | 50 |
| 2 | Graph context (callers, callees, risk) | 200-400 |
| 3 | Memory L0 + L1 (identity, decisions) | 250 |
| 4 | Skills (CONVENTIONS, module doc) | 200-500 |
| 5 | Memory L2 (relevant recall) | remaining |

Skills loaded depend on intent scope:
- ALWAYS: `CONVENTIONS.md`
- SCOPED: target community module doc
- BUG_FIX: `ERROR-PATTERNS.md`
- CROSS_CUTTING: `ARCHITECTURE.md`
- REFACTOR: `RISK-ZONES.md`

## Plan Generation

For medium/big tasks. Uses graph topology:

1. Map affected files from BFS
2. Sort by dependency order (most-imported first)
3. One step per file (max 12 steps)
4. Per-step: functions, risk score, test criteria
5. Final step: run full test suite
6. Saved as `skills/plans/<id>.md` for cross-session access

## Post-Prompt Learning

Runs automatically after every `analyze()`:

- Extracts decisions from natural language (9 regex patterns)
- Extracts entities (person/service/tool)
- Extracts facts (subject-predicate-object)
- Detects outcome (success/failure signals)
- Stores with Wing/Room/Hall metadata + dedup check
- Reinforces patterns: success +0.1, failure -0.15
