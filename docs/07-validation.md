# §25–26 Risk Map & Success Metrics

← [06-delivery.md](./06-delivery.md) | [INDEX](./INDEX.md)

---

## 25. Risk Map

| Risk | Impact | Mitigation |
|---|---|---|
| Skill files become stale | LLM gets wrong conventions | Auto-regen triggers + content hash change detection |
| Local LLM quality too low for plans | Bad plans waste user time | Fall back to OpenRouter for planning; always require user confirmation |
| ChromaDB install friction | Users can't install | Optional: fallback to SQLite FTS5 (lower quality, zero deps) |
| Tree-sitter grammar install issues | Can't parse some languages | Ship pre-compiled; fallback to regex-based extraction |
| Post-prompt extraction is noisy | False decisions pollute memory | Confidence scoring + auto-decay + explicit `forget` |
| Large repos (>10K files) slow | Build takes minutes | Progress bar; parallel parsing; incremental-only after first build |
| Plan too complex for user to review | User skips review, plan is wrong | Keep plans short (max 12 steps); highlight risk per step |
| Agent doesn't call locapb first | Defeats the purpose | Strong system instruction; PreToolUse hook that reminds |

---

## 26. Success Metrics

### Phase 2 (must-hit)

| Metric | Target |
|---|---|
| `locapb_analyze` latency | < 500ms |
| Token reduction (small task) | > 5× vs raw file reads |
| Graph build (500 files) | < 15s |
| Incremental update | < 3s |
| Skill file generation | < 10s total |
| One-prompt completion rate (small tasks) | > 70% |

### Phase 4 (stretch)

| Metric | Target |
|---|---|
| Memory recall accuracy | > 85% ("what did we decide about X?") |
| Pattern effectiveness (5+ uses) | > 0.7 average |
| One-prompt completion (medium, with plan) | > 60% per step |
| Languages supported | 10+ |
| Agent integrations | 7 |
| Install to first `analyze` | < 5 minutes |
| Daily token savings | > 70% |
| Prompts saved per medium task | > 50% |

---

## Summary: Why This Works

```
BEFORE locapb:
  User → Network LLM → reads files → guesses → wrong → user corrects → repeat
  5 prompts, 44K tokens, frustrated user

AFTER locapb:
  User → locapb (local, <500ms, ~$0)
          ├── code graph: exact relationships
          ├── memory: past decisions + patterns
          ├── skills: architecture + conventions
          ├── plan (if needed): step-by-step with full context
          └── assembled payload (~1,500 tokens)
       → Network LLM → has everything → correct answer → done
  1 prompt (small) or 1 per step (medium/big), 9K tokens, happy user
```

**The three superpowers:**
1. **Skills** — the LLM reads auto-generated docs so it KNOWS your project
2. **Sizing** — small tasks execute now, big tasks get plans first
3. **Learning** — every prompt makes the next prompt better

---

*locapb v2 — your codebase's local brain. One prompt to rule them all.*
