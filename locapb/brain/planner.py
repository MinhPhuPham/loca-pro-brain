"""Plan builder for medium/big tasks. Uses graph topology to determine execution order."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from locapb.brain.intent import Intent
from locapb.core.providers import LLMProvider
from locapb.graph.store import GraphStore
from locapb.memory.store import MemoryStore

logger = logging.getLogger(__name__)

MAX_STEPS = 12


@dataclass
class PlanStep:
    step: int
    description: str
    files: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    risk: float = 0.0
    test_criteria: str = ""
    depends_on: list[int] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "step": self.step,
            "description": self.description,
            "files": self.files,
            "functions": self.functions,
            "risk": round(self.risk, 2),
            "test_criteria": self.test_criteria,
            "depends_on": self.depends_on,
        }


def build_plan(
    intent: Intent,
    graph: GraphStore,
    memory: MemoryStore,
    provider: LLMProvider | None = None,
) -> list[PlanStep]:
    """Build a step-by-step execution plan from graph topology.

    Strategy:
    1. Get all affected files from impact radius
    2. Sort by dependency order (files that are imported by others come first)
    3. Group related changes into steps (max 12)
    4. Add risk scores and test criteria per step
    5. Optionally use local LLM for step descriptions
    """
    steps: list[PlanStep] = []

    if not intent.targets:
        steps.append(PlanStep(
            step=1,
            description=f"{intent.action} — {intent.task_type}",
            risk=0.0,
            test_criteria="Verify the change works as expected",
        ))
        return steps

    # Get impact radius
    impact = graph.get_impact_radius(intent.targets[:5], depth=2, limit=200)

    # Group nodes by file
    file_nodes: dict[str, list] = {}
    for node in impact.all_nodes:
        file_nodes.setdefault(node.file_path, []).append(node)

    # Sort files by dependency order: files that are imported by others come first
    file_import_count: dict[str, int] = {}
    for fp in file_nodes:
        # Count how many other files import this one
        count = graph.conn.execute(
            "SELECT COUNT(DISTINCT source_qualified) FROM edges WHERE target_qualified LIKE ? AND kind = 'IMPORTS_FROM'",
            (f"%{fp.split('/')[-1].replace('.py','').replace('.ts','')}%",),
        ).fetchone()[0]
        file_import_count[fp] = count

    sorted_files = sorted(file_nodes.keys(), key=lambda f: -file_import_count.get(f, 0))

    # Build steps: one step per file (or group small files)
    step_num = 0
    for fp in sorted_files[:MAX_STEPS]:
        step_num += 1
        nodes = file_nodes[fp]
        funcs = [n.name for n in nodes if n.kind in ("Function", "Class")]
        max_risk = max((n.risk_score for n in nodes), default=0.0)
        tests = []
        for n in nodes:
            t = graph.get_tests_for(n.qualified_name)
            tests.extend(t)

        # Build description
        if intent.task_type == "bug_fix":
            desc = f"Fix {', '.join(funcs[:3])} in {fp}"
        elif intent.task_type == "feature":
            desc = f"Add/modify {', '.join(funcs[:3])} in {fp}"
        elif intent.task_type == "refactor":
            desc = f"Refactor {', '.join(funcs[:3])} in {fp}"
        else:
            desc = f"Update {fp} ({len(funcs)} functions)"

        test_criteria = ""
        if tests:
            test_criteria = f"Run: {', '.join(t.name for t in tests[:3])}"
        elif funcs:
            test_criteria = f"Add tests for: {', '.join(funcs[:3])}"

        steps.append(PlanStep(
            step=step_num,
            description=desc,
            files=[fp],
            functions=funcs[:10],
            risk=max_risk,
            test_criteria=test_criteria,
            depends_on=list(range(1, step_num)) if step_num > 1 else [],
        ))

    # Add final test step
    if steps:
        step_num += 1
        steps.append(PlanStep(
            step=step_num,
            description="Run full test suite and verify all changes",
            test_criteria="All tests pass, no regressions",
            depends_on=list(range(1, step_num)),
        ))

    # Check memory for relevant patterns
    patterns = memory.get_patterns(task_type=intent.task_type, min_effectiveness=0.6, limit=3)
    if steps and patterns:
        # Annotate first step with pattern advice
        advice = "; ".join(p.pattern for p in patterns)
        steps[0].description += f" [Tip: {advice}]"

    return steps


def save_plan(
    title: str,
    steps: list[PlanStep],
    intent: Intent,
    memory: MemoryStore,
    skills_dir: Any = None,
) -> str:
    """Save a plan to memory and as a skill file. Returns the plan ID."""
    size = "big" if len(steps) > 6 else "medium"
    plan_id = memory.create_plan(
        title=title,
        steps=[s.to_dict() for s in steps],
        task_type=intent.task_type,
        size=size,
        intent_json=json.dumps(intent.to_dict()),
    )

    # F10: Also save as a skill file for persistence across sessions
    if skills_dir:
        _save_plan_as_skill(plan_id, title, steps, skills_dir)

    return plan_id


def _save_plan_as_skill(
    plan_id: str,
    title: str,
    steps: list[PlanStep],
    skills_dir: Any,
) -> None:
    """F10: Save plan as markdown skill file for cross-session persistence.

    Plans in memory.db are only accessible via locapb_memory_* tools.
    Saving as skills/plans/{plan_id}.md makes them discoverable via
    locapb_skill_list and locapb_skill_search.
    """
    from pathlib import Path

    plans_dir = Path(skills_dir) / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)

    lines = [f"# Plan: {title}", f"ID: {plan_id}", ""]
    for step in steps:
        risk_val = step.risk if isinstance(step, PlanStep) else step.get("risk", 0)
        risk_badge = "🔴" if risk_val > 0.5 else "🟡" if risk_val > 0.2 else "🟢"

        desc = step.description if isinstance(step, PlanStep) else step.get("description", "")
        files = step.files if isinstance(step, PlanStep) else step.get("files", [])
        funcs = step.functions if isinstance(step, PlanStep) else step.get("functions", [])
        step_num = step.step if isinstance(step, PlanStep) else step.get("step", 0)

        lines.append(f"## Step {step_num}: {desc}")
        if files:
            lines.append(f"Files: {', '.join(files)}")
        if funcs:
            lines.append(f"Functions: {', '.join(funcs)}")
        lines.append(f"Risk: {risk_badge} {risk_val:.2f}")
        lines.append("")

    try:
        # Use first 8 chars of plan_id for filename
        slug = plan_id[:8] if len(plan_id) > 8 else plan_id
        (plans_dir / f"{slug}.md").write_text("\n".join(lines))
    except Exception:
        logger.debug("Could not save plan as skill file", exc_info=True)

