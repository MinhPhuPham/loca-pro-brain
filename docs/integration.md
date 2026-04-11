# Integration Guide

## MCP Tools (30)

### Primary (call `locapb_analyze` first)

| Tool | Input | Returns |
|------|-------|---------|
| `locapb_analyze` | `task`, `files_hint?` | Full context: intent + graph + memory + skills (~320-2000 tokens) |
| `locapb_plan` | `task`, `size_override?` | Step-by-step plan with files, functions, risk per step |
| `locapb_execute_step` | `plan_id`, `step_number` | Context for one plan step |
| `locapb_status` | — | Workspace health: nodes, edges, decisions, patterns |
| `locapb_suggest` | `task` | Quick classification: type, size, workflow, confidence |

### Code Graph (9)

| Tool | Input | Returns |
|------|-------|---------|
| `locapb_graph_search` | `pattern`, `kind?`, `limit?` | Nodes matching name |
| `locapb_graph_impact` | `target`, `depth?`, `detail_level?` | Callers + callees + tests (blast radius) |
| `locapb_graph_risk` | `target` | Risk score (0-1) with factors |
| `locapb_graph_flows` | `top?` | Execution flows by criticality |
| `locapb_graph_flow_detail` | `flow_id` | Full node chain for one flow |
| `locapb_graph_community` | `community_id` | Members, cohesion, files |
| `locapb_graph_tests` | `target` | Test coverage for a node |
| `locapb_graph_architecture` | — | Full overview: stats, languages, communities |
| `locapb_graph_diff` | `base?` | Changed files + affected nodes since commit |

### Memory (6)

| Tool | Input | Returns |
|------|-------|---------|
| `locapb_memory_search` | `query`, `top_k?` | L3 deep search (FTS + vector) |
| `locapb_memory_decisions` | `category?` | Active decisions list |
| `locapb_memory_facts` | `subject` | Current facts for a subject |
| `locapb_memory_history` | `target`, `limit?` | Past prompts about a topic |
| `locapb_memory_patterns` | `task_type?`, `min_effectiveness?` | Success patterns |
| `locapb_memory_entities` | `kind?` | Known entities (people, services, tools) |

### Learning (3)

| Tool | Input | Effect |
|------|-------|--------|
| `locapb_feedback` | `outcome` (success/partial/failed), `note?` | Updates prompt outcome, reinforces/weakens patterns |
| `locapb_remember` | `decision`, `category?`, `topic?` | Stores decision in memory + vector index |
| `locapb_forget` | `decision_query` | Marks matching decisions as superseded |

### Skills (3)

| Tool | Input | Returns |
|------|-------|---------|
| `locapb_skill_read` | `path` | Content of a skill file |
| `locapb_skill_list` | — | All skill files with token counts |
| `locapb_skill_search` | `query` | Search across skills (weighted scoring) |

### Workspace (4)

| Tool | Input | Effect |
|------|-------|--------|
| `locapb_build` | `force?` | Full rebuild via MCP |
| `locapb_update` | — | Incremental update |
| `locapb_snapshot` | `label?` | Save context snapshot |
| `locapb_config` | `key?`, `value?` | View/update config |

## Agent Setup

### Claude Code (full hook support)

```bash
locapb hooks install
```

Installs:
- **PreToolUse hook** — injects graph context before Read/Edit/Grep calls
- **PostToolUse hook** — triggers learning after git commit/merge
- **Stop hook** — runs `learn_from_changes` at session end
- **MCP server** — registered via `claude mcp add`

The hook script (`locapb-hook.cjs`) follows the GitNexus pattern: read JSON stdin → dispatch → spawnSync CLI → return additionalContext.

### Codex

```bash
locapb hooks codex --path /your/project
```

Creates `.codex/config.toml` (MCP registration) + `AGENTS.md` (system instruction).

### Cursor

```bash
locapb hooks cursor --path /your/project
```

Creates `.cursor/mcp.json` + `.cursorrules`.

### Any Agent

```bash
locapb hooks show-config  # Print MCP JSON — paste into your agent
```

## Configuration

Three levels, deep-merged (workspace wins):

```
Built-in defaults
  └── ~/.locapb/config.toml           # global
       └── ~/.locapb/workspaces/<hash>/config.toml  # per-workspace
```

### Key settings

```toml
languages = ["python", "typescript", "javascript"]
max_file_size_kb = 500

[graph]
max_depth = 2
max_nodes_per_query = 200

[graph.risk_weights]
callers = 0.25
test_coverage = 0.25
security = 0.15
flows = 0.15
community_crossing = 0.20

[memory]
l1_max_decisions = 10
l2_top_k = 5
pattern_reinforce_delta = 0.1
pattern_weaken_delta = -0.15
regen_prompt_interval = 5

[skills]
token_budget = 500

[providers.local]
enabled = true
model = "llama3.2:3b"
url = "http://localhost:11434"

[providers.lmstudio]
url = "http://localhost:1234/v1"

[providers.openrouter]
enabled = false
api_key_env = "OPENROUTER_API_KEY"
```

## Hook Events

| Event | When | What locapb does |
|-------|------|-----------------|
| PreToolUse (Read/Edit/Grep) | Before file access | Inject graph context (callers, risk, tests) |
| PostToolUse (Bash) | After git commit/merge | Trigger incremental learning |
| Stop | Session ends | Full `learn_from_changes` pipeline |
