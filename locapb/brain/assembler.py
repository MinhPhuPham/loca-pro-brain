"""Token-budgeted context assembly. Priority ordering: intent > graph > memory > skills."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from locapb.brain.intent import Intent
from locapb.brain.skill_selector import SkillFile
from locapb.core.tokens import estimate_tokens, truncate_to_tokens
from locapb.graph.store import ImpactResult
from locapb.memory.layers import MemoryContext


@dataclass
class AnalysisResult:
    """The assembled context payload returned to the AI agent."""

    content: str
    intent: Intent
    size: str
    tokens_used: int
    graph_stats: dict
    memory_stats: dict
    skills_loaded: list[str]
    suggested_workflow: list[str] | None = None

    def to_dict(self) -> dict:
        d = {
            "intent": self.intent.to_dict(),
            "size": self.size,
            "workflow": "execute_now" if self.size == "small" else "plan_then_execute",
            "context": self.content,
            "tokens_used": self.tokens_used,
            "graph_stats": self.graph_stats,
            "memory_stats": self.memory_stats,
            "skills_loaded": self.skills_loaded,
        }
        if self.suggested_workflow:
            d["suggested_workflow"] = self.suggested_workflow
        return d


def assemble_payload(
    intent: Intent,
    size: str,
    impact: ImpactResult | None,
    memory_ctx: MemoryContext,
    skills: list[SkillFile],
    total_budget: int = 2000,
    detail_level: str | None = None,
) -> AnalysisResult:
    """Assemble the final context payload within token budget.

    F6: detail_level controls graph output verbosity (CRG §5.5).
    If None, auto-selected based on remaining budget after L0+L1.

    Priority order:
    1. Intent summary (~50 tokens)
    2. Graph context (~200-400 tokens)
    3. Memory L0+L1 (~250 tokens)
    4. Skills (~200-500 tokens)
    5. Memory L2 (remaining budget)
    """
    sections: list[str] = []
    used = 0

    # Priority 1: Intent summary
    intent_section = _format_intent(intent, size)
    tokens = estimate_tokens(intent_section)
    sections.append(intent_section)
    used += tokens

    # Priority 2: Graph context (auto-select format by blast radius size)
    if impact and impact.total_count > 0:
        max_graph = min(400, total_budget - used)
        if impact.total_count > 15:
            # Large blast radius: use compact AAAK format (~30 tokens/function)
            graph_section = _format_graph_compact(impact, max_nodes=20)
        else:
            # Small blast radius: use detailed format
            graph_section = _format_graph(impact, intent, max_tokens=max_graph)
        graph_section = truncate_to_tokens(graph_section, max_graph)
        tokens = estimate_tokens(graph_section)
        sections.append(graph_section)
        used += tokens

    # Priority 3: Memory L0 + L1
    if memory_ctx.l0 or memory_ctx.l1:
        max_mem = min(250, total_budget - used)
        mem_section = truncate_to_tokens(
            f"{memory_ctx.l0}\n\n{memory_ctx.l1}".strip(),
            max_mem,
        )
        tokens = estimate_tokens(mem_section)
        sections.append(mem_section)
        used += tokens

    # Priority 4: Skills
    skills_loaded = []
    for skill in skills:
        if used >= total_budget:
            break
        max_skill = total_budget - used
        skill_content = truncate_to_tokens(skill.content, max_skill)
        tokens = estimate_tokens(skill_content)
        sections.append(skill_content)
        used += tokens
        skills_loaded.append(skill.path)

    # Priority 5: Memory L2
    if used < total_budget and memory_ctx.l2:
        max_l2 = total_budget - used
        l2_section = truncate_to_tokens(memory_ctx.l2, max_l2)
        tokens = estimate_tokens(l2_section)
        sections.append(l2_section)
        used += tokens

    content = "\n\n---\n\n".join(s for s in sections if s.strip())

    return AnalysisResult(
        content=content,
        intent=intent,
        size=size,
        tokens_used=used,
        graph_stats=_graph_stats(impact),
        memory_stats=memory_ctx.stats(),
        skills_loaded=skills_loaded,
    )


def _format_intent(intent: Intent, size: str) -> str:
    """Format intent as a concise summary."""
    lines = [
        f"## Task Analysis",
        f"Type: {intent.task_type} | Size: {size} | Action: {intent.action} | Scope: {intent.scope}",
    ]
    if intent.targets:
        lines.append(f"Targets: {', '.join(intent.targets[:5])}")
    return "\n".join(lines)


def _format_graph(impact: ImpactResult, intent: Intent, max_tokens: int) -> str:
    """Format graph context as markdown."""
    lines = ["## Code Context"]

    # Targets (with docstring if available)
    for n in impact.seeds[:5]:
        desc = ""
        if n.extra:
            try:
                import json as _json
                extra = _json.loads(n.extra) if isinstance(n.extra, str) else n.extra
                if extra and extra.get("docstring"):
                    desc = f" — {extra['docstring']}"
            except (ValueError, TypeError):
                pass
        lines.append(f"**{n.name}** ({n.kind}) — `{n.file_path}:{n.line_start}-{n.line_end}` "
                    f"risk: {n.risk_score:.2f}{desc}")

    # Callers
    if impact.backward:
        callers = ", ".join(n.name for n in impact.backward[:8])
        lines.append(f"Callers: {callers}")

    # Callees
    if impact.forward:
        callees = ", ".join(n.name for n in impact.forward[:8])
        lines.append(f"Callees: {callees}")

    # Test coverage warning
    has_tests = any(n.kind == "Test" for n in impact.all_nodes)
    if not has_tests and intent.targets:
        lines.append("**WARNING: No test coverage detected for target(s)**")

    result = "\n".join(lines)
    return truncate_to_tokens(result, max_tokens)


def _format_graph_compact(impact: ImpactResult, max_nodes: int = 20) -> str:
    """AAAK-style compact view: ~30 tokens per function.

    Format: file|func(params)→ret|callers:N|risk:★★★
    Used when blast radius is large (>10 nodes) for token efficiency.
    """
    lines = ["## Code Context (compact)"]
    sorted_nodes = sorted(impact.all_nodes, key=lambda x: x.risk_score, reverse=True)

    for n in sorted_nodes[:max_nodes]:
        if n.kind == "File":
            continue
        module = Path(n.file_path).stem if n.file_path else "?"
        params = n.params[:30] if n.params else ""
        ret = n.return_type[:15] if n.return_type else ""
        stars = "!" * min(5, int(n.risk_score * 5) + 1)
        line = f"{module}|{n.name}"
        if params:
            line += f"({params})"
        if ret:
            line += f"→{ret}"
        line += f"|{stars}"
        lines.append(line)

    return "\n".join(lines)


def _graph_stats(impact: ImpactResult | None) -> dict:
    if not impact:
        return {"total_affected": 0}
    return {
        "seeds": len(impact.seeds),
        "callers": len(impact.backward),
        "callees": len(impact.forward),
        "total_affected": impact.total_count,
    }
