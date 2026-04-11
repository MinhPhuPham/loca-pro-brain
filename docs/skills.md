# Skill Generator (Layer 4)

Auto-generates LLM-optimized markdown from the code graph and memory. These replace raw file reads — the LLM gets a curated summary instead of scanning the whole codebase.

## Generated Files

| File | Source | Max tokens | Regenerated when |
|------|--------|-----------|-----------------|
| `ARCHITECTURE.md` | Graph communities, language distribution, decisions | 800 | build |
| `CONVENTIONS.md` | Memory decisions (convention), naming patterns, import style, test coverage | 300 | build, new decision |
| `GRAPH_REPORT.md` | Full audit: stats, god nodes, risk zones, confidence, gaps | 1,000 | build |
| `RISK-ZONES.md` | Top-10 nodes by risk score + untested functions | 200 | build, risk change |
| `DEPENDENCY-MAP.md` | Most-imported modules, files with most deps | 300 | build |
| `TEST-MAP.md` | Test→target mappings from TESTED_BY edges | 200 | build |
| `WORKFLOWS.md` | Success patterns by task type (from memory) | 400 | 5 prompts |
| `ERROR-PATTERNS.md` | Failed prompts + ineffective patterns | 200 | new failure |
| `modules/<cluster>.md` | Per-community: functions, classes, tests | 400 each | build |
| `plans/<id>.md` | Saved execution plans | variable | plan created |

## GRAPH_REPORT.md

A human+LLM audit trail generated on every `locapb build`:

```markdown
## 1. Corpus Stats — files, nodes, edges, languages
## 2. Architecture Map — communities with cohesion
## 3. God Nodes — top-10 most-connected entities
## 4. Risk Zones — top-10 by risk_score
## 5. Test Coverage Gaps — functions without TESTED_BY
## 6. Edge Confidence — EXTRACTED / INFERRED / AMBIGUOUS counts
## 7. Knowledge Gaps — isolated nodes
```

## Skill Selection (by Brain Router)

Not all skills are loaded every prompt. The Brain Router selects based on intent:

| Intent | Skills loaded |
|--------|-------------|
| Any task | `CONVENTIONS.md` (always) |
| Specific module | `modules/<target-cluster>.md` |
| bug_fix / debug | `ERROR-PATTERNS.md` |
| cross_cutting | `ARCHITECTURE.md` |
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

## Claude-Skills Catalog

External skills from [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills):

```bash
locapb skills sync        # Clone repo locally (~/.locapb/skills-repo/)
locapb skills suggest     # Match your project against 195 skills
locapb skills suggest --use-llm  # LLM-enhanced matching
```

Matching uses: language overlap, framework detection, keyword scoring from function names. Optional Ollama LLM re-ranking.
