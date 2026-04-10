# §14–15 Integration Model & MCP Tool Surface

← [03-task-flows.md](./03-task-flows.md) | Next → [05-system-design.md](./05-system-design.md)

---

## 14. Integration Model — How locapb Fits Into AI Agents

locapb is an **MCP server** that runs alongside your AI coding agent. It does NOT replace Claude Code, Codex, or Cursor — it makes them smarter.

```
┌──────────────────────────────────────────────────────────────────────┐
│                        YOUR TERMINAL / IDE                            │
│                                                                       │
│  ┌────────────────────────────────────────────────────────────────┐   │
│  │  AI Agent (Claude Code / Codex / Cursor / Copilot / Gemini)   │   │
│  │                                                                │   │
│  │  The agent sees locapb as just another MCP tool.               │   │
│  │  It calls locapb_analyze FIRST on every prompt.                │   │
│  │  locapb returns pre-assembled context.                         │   │
│  │  The agent uses that context to do the actual work.            │   │
│  │                                                                │   │
│  │  For medium/big tasks:                                         │   │
│  │  Agent calls locapb_plan → gets step-by-step plan              │   │
│  │  Agent calls locapb_execute_step for each step                 │   │
│  │  Agent calls locapb_feedback after each step                   │   │
│  └────────┬──────────────────────────────────────────┬────────────┘   │
│           │ MCP stdio                                │ MCP stdio      │
│           ▼                                          ▼                │
│  ┌────────────────┐                         ┌────────────────┐        │
│  │  locapb server │ (local, always running) │  other MCPs    │        │
│  │  port: stdio   │                         │  (filesystem,  │        │
│  │                │                         │   git, etc.)   │        │
│  └────────────────┘                         └────────────────┘        │
└──────────────────────────────────────────────────────────────────────┘
```

### Installation per agent

```bash
# Claude Code
locapb init                                    # in your repo
locapb hook install --agent claude-code        # auto-configures MCP

# This adds to .claude/settings.json:
# {
#   "mcpServers": {
#     "locapb": {
#       "command": "locapb",
#       "args": ["serve", "--workspace", "/path/to/repo"]
#     }
#   }
# }

# Codex
locapb hook install --agent codex
# Writes to AGENTS.md + .codex/ config

# Cursor
locapb hook install --agent cursor
# Writes to ~/.cursor/mcp.json

# Generic (any MCP-compatible agent)
locapb hook install --agent generic
# Prints JSON config for manual addition
```

### The "always call locapb first" instruction

When hooks are installed, locapb injects a system instruction into the agent:

```markdown
## locapb — Local Project Brain

You have access to the `locapb` MCP server for this workspace.

**RULE: Call `locapb_analyze` FIRST before reading files or writing code.**

locapb returns pre-assembled context including:
- Exact code relationships (callers, callees, tests)
- Past decisions and conventions for this project
- Risk assessment and suggested approach
- Step-by-step plan for medium/big tasks

This saves tokens and prevents mistakes. The context from locapb is more
accurate than reading files manually because it includes relationship data
you cannot see from file contents alone.

### Available tools:
- `locapb_analyze(task)` — PRIMARY: get context for any task
- `locapb_plan(task)` — Get execution plan for medium/big tasks
- `locapb_execute_step(plan_id, step)` — Get context for one plan step
- `locapb_feedback(outcome)` — Report success/failure (improves future context)
- `locapb_remember(decision)` — Store an important decision
- `locapb_graph_*` — Direct graph queries (if you need more detail)
- `locapb_memory_*` — Direct memory queries
```

---

## 15. MCP Server — Tool Surface

### 30 tools organized by role

```
PRIMARY (the agent should call these)
  locapb_analyze            ← Analyze task, return full context package
  locapb_plan               ← Build execution plan (medium/big tasks)
  locapb_execute_step       ← Get context for one step of a plan
  locapb_status             ← Workspace health: graph stats, memory stats
  locapb_suggest            ← Given task, suggest approach without full analysis

LEARNING (called after work is done)
  locapb_feedback           ← Report outcome: success/partial/failed
  locapb_remember           ← Explicitly store a decision or fact
  locapb_forget             ← Mark a decision/fact as superseded

CODE GRAPH (direct queries when agent needs more detail)
  locapb_graph_search       ← Find nodes by name/pattern
  locapb_graph_impact       ← Blast radius (callers + callees, depth N)
  locapb_graph_risk         ← Risk score for a node or file
  locapb_graph_flows        ← List execution flows
  locapb_graph_flow_detail  ← Full detail for one flow
  locapb_graph_community    ← Get community members + stats
  locapb_graph_tests        ← Test coverage for a node/file
  locapb_graph_architecture ← Full architecture overview
  locapb_graph_diff         ← What changed since last commit

MEMORY (direct queries)
  locapb_memory_search      ← Semantic search across all memory
  locapb_memory_decisions   ← List active decisions
  locapb_memory_facts       ← Query temporal facts
  locapb_memory_history     ← Past prompts about a topic/file
  locapb_memory_patterns    ← Success patterns for a task type
  locapb_memory_entities    ← Known entities list

SKILLS (access generated docs)
  locapb_skill_read         ← Read a specific skill file
  locapb_skill_list         ← List available skill files
  locapb_skill_search       ← Search across all skill files

WORKSPACE
  locapb_build              ← Full graph + skills build
  locapb_update             ← Incremental update
  locapb_snapshot           ← Save named context snapshot
  locapb_config             ← View/update config
```
