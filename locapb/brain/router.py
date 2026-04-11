"""Brain Router — Main orchestrator. Coordinates all 4 engines for the analyze() pipeline."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from locapb.brain.assembler import AnalysisResult, assemble_payload
from locapb.brain.intent import Intent, classify_intent
from locapb.brain.sizer import size_task
from locapb.brain.skill_selector import select_skills
from locapb.core.config import Config
from locapb.graph.store import GraphStore, ImpactResult
from locapb.memory.layers import MemoryContext, MemoryStack
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import VectorBackend

logger = logging.getLogger(__name__)

# F9: CRG §4.8 — named workflow prompts to guide LLM tool-chaining
WORKFLOW_TEMPLATES = {
    "bug_fix": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Read target function source and callers from graph context",
        "3. Apply fix following conventions from skills",
        "4. Add/update tests (check locapb's test gap warnings)",
        "5. Call locapb_feedback(outcome='success|failure')",
    ],
    "feature": [
        "1. Call locapb_plan(task='{task}')",
        "2. Review generated plan steps",
        "3. Execute each step with locapb_execute_step",
        "4. Call locapb_feedback after completion",
    ],
    "refactor": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Review blast radius and callers",
        "3. Refactor in dependency order (callees first)",
        "4. Verify all callers still work",
        "5. Call locapb_feedback(outcome='success|failure')",
    ],
    "debug": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Call locapb_memory_search for similar past issues",
        "3. Trace execution flow from entry point",
        "4. Call locapb_feedback after resolution",
    ],
    "review": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Check risk scores and test coverage",
        "3. Review god nodes and blast radius",
        "4. Report findings",
    ],
    "question": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Use graph context and memory to answer",
        "3. Reference skill files for conventions",
    ],
    "deploy": [
        "1. Call locapb_analyze(task='{task}')",
        "2. Check risk zones for untested code",
        "3. Review recent changes with locapb_graph_diff",
        "4. Call locapb_feedback after deployment",
    ],
}


class BrainRouter:
    """Main orchestrator: analyze() pipeline connecting all 4 engines.

    Flow:
    1. INTENT — classify task type, targets, scope
    2. SIZE — determine small/medium/big
    3. GRAPH CONTEXT — BFS blast radius, callers, callees, tests
    4. MEMORY CONTEXT — L0+L1+L2 from 4-layer stack
    5. SKILL SELECTION — token-budgeted skill files
    6. ASSEMBLE — build final context payload
    """

    def __init__(
        self,
        graph: GraphStore,
        memory: MemoryStore,
        vectors: VectorBackend,
        memory_stack: MemoryStack,
        skills_dir: Path,
        config: Config,
    ):
        self.graph = graph
        self.memory = memory
        self.vectors = vectors
        self.memory_stack = memory_stack
        self.skills_dir = skills_dir
        self.config = config

    def analyze(self, task: str, files_hint: list[str] | None = None) -> AnalysisResult:
        """Main entry point. Full analyze pipeline, target <500ms."""

        # Step 1: Classify intent (~5ms)
        intent = classify_intent(task, files_hint, self.graph)
        logger.debug("Intent: %s (confidence: %.2f)", intent.task_type, intent.confidence)

        # Step 2: Size task (~2ms)
        size = size_task(intent, self.graph)
        logger.debug("Size: %s", size)

        # Step 3: Gather graph context (~10ms)
        impact: ImpactResult | None = None
        if intent.targets:
            depth = 1 if intent.scope == "single_function" else 2
            max_nodes = 50 if intent.scope == "cross_cutting" else 200
            impact = self.graph.get_impact_radius(
                intent.targets[:5], depth=depth, limit=max_nodes
            )

        # Step 4: Gather memory context (~15ms)
        from locapb.memory.hierarchy import infer_room_from_intent
        room = infer_room_from_intent(intent)

        memory_ctx = self.memory_stack.gather(
            categories=intent.decision_categories(),
            keywords=intent.keywords,
            target_communities=intent.target_communities,
            task_type=intent.task_type,
            targets=intent.targets[:5],
            wing="workspace",
            room=room,
        )

        # Step 5: Select skills (~3ms)
        skill_budget = self.config.get("skills.token_budget", 500)
        skills = select_skills(intent, self.skills_dir, token_budget=skill_budget)

        # Step 6: Assemble payload (~5ms)
        result = assemble_payload(
            intent=intent,
            size=size,
            impact=impact,
            memory_ctx=memory_ctx,
            skills=skills,
            total_budget=2000,
        )

        # Include suggested workflow (F9)
        result.suggested_workflow = WORKFLOW_TEMPLATES.get(intent.task_type, WORKFLOW_TEMPLATES["bug_fix"])

        # Post-prompt learning: extract decisions/entities/facts automatically
        from locapb.brain.post_prompt import post_prompt_learning
        post_prompt_learning(
            user_input=task,
            memory=self.memory,
            graph=self.graph,
            vectors=self.vectors,
        )

        return result

    def suggest(self, task: str) -> dict[str, Any]:
        """Lightweight suggestion without full analysis."""
        intent = classify_intent(task, None, self.graph)
        size = size_task(intent, self.graph)

        return {
            "task_type": intent.task_type,
            "action": intent.action,
            "scope": intent.scope,
            "size": size,
            "workflow": "execute_now" if size == "small" else "plan_then_execute" if size == "medium" else "full_planning",
            "targets_found": len(intent.targets),
            "confidence": intent.confidence,
            "suggested_workflow": WORKFLOW_TEMPLATES.get(intent.task_type, WORKFLOW_TEMPLATES["bug_fix"]),
        }
