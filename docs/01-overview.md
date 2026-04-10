# §1–3 Overview

← [INDEX](./INDEX.md) | Next → [02-engines.md](./02-engines.md)

---

## 1. The Real Problem

Network LLMs (Claude Code, Codex, GPT, Gemini) fail not because they're dumb — they fail because they're **blind**:

```
PROMPT 1: "Fix the payment bug from customer feedback"
  LLM: reads 5 files, guesses which function... WRONG function. Wastes 8,000 tokens.

PROMPT 2: "No, I mean processPayment in service.py"
  LLM: reads service.py (2,000 lines), edits wrong section. 12,000 more tokens.

PROMPT 3: "It broke the tests now"
  LLM: didn't know tests existed. Reads test file. 6,000 more tokens.

PROMPT 4: "You forgot we decided to use the Result<T> pattern"
  LLM: has no memory of past decisions. Rewrites with try/catch. 8,000 more tokens.

PROMPT 5: "Please redo with Result<T> and also handle the webhook caller"
  LLM: didn't know webhookReceiver calls processPayment. Partial fix. 10,000 tokens.

Total: 5 prompts, 44,000 tokens, STILL not right.
```

**The root causes:**

| Problem | Why it happens | Cost |
|---|---|---|
| No architecture knowledge | LLM doesn't know how files/functions relate | Edits wrong code |
| No memory | LLM forgets decisions from previous sessions | Re-explains constantly |
| No skill/workflow docs | LLM doesn't know project conventions or patterns | Produces non-conforming code |
| No task sizing | LLM treats a 500-line refactor the same as a 5-line fix | Starts coding before planning |
| No relationship awareness | LLM doesn't know callers/callees/tests | Breaks dependent code |

**locapb fixes ALL FIVE** — locally, before the network LLM even sees the prompt.

---

## 2. The locapb Solution

```
USER: "Fix the payment bug from customer feedback"
         │
         ▼
    ┌─────────────────────────────────────────────────────────────┐
    │  locapb (runs locally, <500ms, ~$0)                        │
    │                                                             │
    │  1. INTENT: bug_fix → processPayment (graph search)        │
    │  2. SIZE: small (single function, 1 file, clear target)    │
    │  3. GRAPH: callers, callees, tests, risk score             │
    │  4. MEMORY: "Last time: idempotency key bug. Decision:     │
    │     use Result<T> pattern. Alice owns payments."            │
    │  5. SKILLS: loads ARCHITECTURE.md + payments-module.md      │
    │     + error-handling-conventions.md                         │
    │  6. PLAN: For small task → no plan needed, execute now      │
    │  7. ASSEMBLE: structured context (~800 tokens)              │
    └──────────────────────────┬──────────────────────────────────┘
                               │
                               ▼
    ┌─────────────────────────────────────────────────────────────┐
    │  Network LLM (Claude Code / Codex / GPT)                    │
    │                                                             │
    │  Receives: exact function + callers + tests + conventions   │
    │  + past decisions + risk warnings                           │
    │                                                             │
    │  → Fixes processPayment correctly                           │
    │  → Uses Result<T> pattern (from skill doc)                  │
    │  → Updates the 3 callers (from graph)                       │
    │  → Adds missing test (from risk warning)                    │
    │                                                             │
    │  ONE PROMPT. DONE. ~2,000 tokens total.                     │
    └─────────────────────────────────────────────────────────────┘
```

**For medium/big tasks, locapb does MORE work locally before asking the network LLM:**

```
SMALL  → locapb assembles context → Network LLM executes immediately
MEDIUM → locapb builds step-by-step plan → User confirms → Network LLM executes plan
BIG    → locapb builds full implementation plan with file list, order, tests
         → User reviews/edits plan → Network LLM executes step by step
```

---

## 3. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         AI AGENT (Claude Code / Codex / Cursor / …)    │
└──────────────────────────────┬──────────────────────────────────────────┘
                               │  MCP stdio (JSON-RPC 2.0)
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        locapb MCP SERVER                                │
│                                                                         │
│  ┌───────────────────────────────────────────────────────────────┐      │
│  │                    ENGINE 4: BRAIN ROUTER                     │      │
│  │           (orchestrator — intent, sizing, assembly)           │      │
│  │                                                               │      │
│  │  analyze_intent() → size_task() → select_workflow()           │      │
│  │       → assemble_context() → build_plan_if_needed()           │      │
│  └────────┬──────────────┬──────────────────┬────────────────────┘      │
│           │              │                  │                           │
│  ┌────────▼───────┐ ┌───▼──────────┐ ┌─────▼──────────────┐           │
│  │ ENGINE 1:      │ │ ENGINE 2:    │ │ ENGINE 3:          │           │
│  │ CODE GRAPH     │ │ WORKSPACE    │ │ SKILL GENERATOR    │           │
│  │                │ │ MEMORY       │ │                    │           │
│  │ • Tree-sitter  │ │ • Prompts    │ │ • ARCHITECTURE.md  │           │
│  │ • SQLite graph │ │ • Decisions  │ │ • MODULE docs      │           │
│  │ • BFS blast    │ │ • Facts (KG) │ │ • CONVENTIONS.md   │           │
│  │ • Risk scores  │ │ • Patterns   │ │ • WORKFLOWS.md     │           │
│  │ • Flows        │ │ • Entities   │ │ • ERROR-PATTERNS.md│           │
│  │ • Communities  │ │ • Vectors    │ │ • TEST-MAP.md      │           │
│  └────────────────┘ └──────────────┘ └────────────────────┘           │
│                                                                         │
│  ┌─────────────────────────────────────────────────────────────────┐    │
│  │                    LLM PROVIDER LAYER                           │    │
│  │    Ollama (local) │ LM Studio │ OpenRouter │ Direct API         │    │
│  └─────────────────────────────────────────────────────────────────┘    │
│                                                                         │
│  ┌─────────────────────────────────────────────────────────────────┐    │
│  │                    WORKSPACE STORE                               │    │
│  │  ~/.locapb/workspaces/<hash>/                                   │    │
│  │  graph.db │ memory.db │ vectors/ │ skills/ │ config.toml        │    │
│  └─────────────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────────────┘
```
