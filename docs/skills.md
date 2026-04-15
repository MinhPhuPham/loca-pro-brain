# Skill Generator (Layer 4)

## Overview

Auto-generates LLM-optimized markdown from the code graph and memory. These replace raw file reads — the LLM gets a curated summary instead of scanning the whole codebase.

**2 files, 555 lines**

```
locapb/skills/
├── generator.py    # 453 lines — Orchestrator: generates 7 skill types + per-community modules
└── report.py       # 102 lines — GRAPH_REPORT.md: 7-section audit trail
```

## Generated Skill Files

| File | Source | Max tokens | What it contains |
|------|--------|-----------|-----------------| 
| `ARCHITECTURE.md` | Graph communities + decisions | 800 | Module map, language distribution, community cohesion, architectural decisions |
| `CONVENTIONS.md` | Memory decisions + code AST | 300 | Naming patterns (snake_case/camelCase), import style, test coverage %, tool decisions |
| `GRAPH_REPORT.md` | Full graph audit | 1,000 | 7 sections: stats, architecture, god nodes, risks, test gaps, confidence, knowledge gaps |
| `RISK-ZONES.md` | Risk scores + test edges | 200 | Top-15 high-risk nodes + top-15 untested functions |
| `DEPENDENCY-MAP.md` | Import edges | 300 | Most-imported modules + files with most dependencies |
| `TEST-MAP.md` | TESTED_BY edges | 200 | Test→target mappings grouped by test file |
| `WORKFLOWS.md` | Memory success patterns | 400 | Patterns by task type with effectiveness scores + recent successes |
| `ERROR-PATTERNS.md` | Memory failure history | 200 | Failed prompts + weak patterns (effectiveness < 0.4) |
| `modules/<name>.md` | Per-community data | 400 each | Members grouped by kind (Class/Function/Test), up to 10 communities |

## GRAPH_REPORT.md — 7-Section Audit Trail

Generated on every `locapb build`:

```markdown
## 1. Corpus Stats — files, nodes, edges, languages, function/class/test counts
## 2. Architecture Map — communities with cohesion scores (up to 15)
## 3. God Nodes — top-10 by degree + risk (most-connected entities)
## 4. Risk Zones — top-10 by risk_score > 0.3
## 5. Test Coverage Gaps — untested functions (up to 15)
## 6. Edge Confidence — EXTRACTED / INFERRED / AMBIGUOUS counts
## 7. Knowledge Gaps — isolated nodes (no incoming or outgoing edges)
```

## CONVENTIONS.md — Auto-Detected Patterns

Generated from a combination of graph analysis and memory decisions:

| Section | Source | How detected |
|---------|--------|-------------|
| Explicit Conventions | `decisions` table (category="convention") | User stored via `locapb_remember` |
| Import Style | `edges` table (kind="IMPORTS_FROM") | Count relative vs absolute imports |
| Naming Pattern | `nodes` table (kind="Function") | Count snake_case vs camelCase in first 50 functions |
| Test Coverage | `nodes` table (kind="Test","Function") | Ratio of Test to Function node count |
| Tool Choices | `decisions` table (category="tool") | User stored via `locapb_remember` |

## Skill Selection (by Brain Router)

Not all skills are loaded every prompt. The Brain Router selects based on intent:

| Intent | Skills loaded |
|--------|-------------| 
| Any task | `CONVENTIONS.md` (always) |
| Specific module | `modules/<target-cluster>.md` |
| bug_fix / debug | `ERROR-PATTERNS.md` |
| cross_cutting / architecture | `ARCHITECTURE.md` |
| refactor / migration | `RISK-ZONES.md` |
| Adding tests | `TEST-MAP.md` |

Total loaded per prompt: 300–600 tokens (within 500-token budget).

## Regeneration Triggers

| Trigger | What regenerates | Speed |
|---------|-----------------|-------| 
| `locapb build` | Everything from scratch | 5-30s |
| `locapb update` / git commit | Affected module docs, risk if changed | 1-5s |
| Every 5 prompts | CONVENTIONS, WORKFLOWS, ERROR-PATTERNS | <1s |
| New decision stored | CONVENTIONS.md | <1s |
| New failure recorded | ERROR-PATTERNS.md | <1s |

## Module Docs (`modules/<name>.md`)

One per community (up to 10), containing:

```markdown
# <community_name>

**<N> nodes**, cohesion: <score>

## Classes (N)
- `ClassName` — file_path:line

## Functions (N)
- `funcName` — file_path:line

## Tests (N)
- `test_funcName` — file_path:line
```

If no communities detected (igraph not installed), falls back to grouping by top-level directory.

## Claude-Skills Catalog

External skills from [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills):

```bash
locapb skills sync        # Clone repo locally (~/.locapb/skills-repo/)
locapb skills suggest     # Match your project against 195 skills
locapb skills suggest --use-llm  # LLM-enhanced matching
```

Matching uses: language overlap, framework detection, keyword scoring from function names. Optional Ollama LLM re-ranking.

## User Skills Registry (`skills_control/registry.py`)

**343 lines**. Per-workspace skill management. Skills are self-contained folders:

```
skill-name/
  SKILL.md          — main instruction file (YAML frontmatter + markdown)
  references/       — topic-specific knowledge files (loaded on demand)
  scripts/          — optional helper scripts
  assets/           — optional templates/data
```

### Sources

| Source | Install command |
|--------|---------------| 
| GitHub | `locapb skills install github:owner/repo/subdir` |
| Local | `locapb skills install local:/path/to/skill` |
| Catalog | `locapb skills install catalog:skill-name` |

### MCP Tools (4)

| Tool | What it does |
|------|-------------| 
| `locapb_uskill_list` | List installed skills, filter by language |
| `locapb_uskill_read` | Read SKILL.md or a specific reference file |
| `locapb_uskill_refs` | List available reference files for a skill |
| `locapb_uskill_search` | Search across installed skills by keyword |

### Storage

Skills stored in `~/.locapb/workspaces/<hash>/user-skills/` with a `skills-registry.json` index. GitHub-sourced skills support `update_all()` for batch git pull.
