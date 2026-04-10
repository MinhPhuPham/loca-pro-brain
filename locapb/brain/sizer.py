"""Task sizing: small / medium / big."""

from __future__ import annotations

from locapb.brain.intent import Intent
from locapb.graph.store import GraphStore


def size_task(intent: Intent, graph: GraphStore) -> str:
    """Determine task size based on scope, affected files/functions, and community crossing.

    Score calculation:
    - Files involved: <=2 (+0), <=8 (+1), >8 (+2)
    - Functions involved: <=5 (+0), <=20 (+1), >20 (+2)
    - Community crossing: <=1 (+0), <=3 (+1), >3 (+2)
    - Task type complexity: question/debug (+0), bug_fix/feature (+1), refactor/migration (+2)
    - Action scope: single_function (+0), module (+1), cross_cutting/architecture (+2)

    Result: 0-2 = SMALL, 3-5 = MEDIUM, 6+ = BIG
    """
    score = 0

    # Files involved
    if intent.targets:
        impact = graph.get_impact_radius(intent.targets[:5], depth=1, limit=100)
        files = set()
        for n in impact.all_nodes:
            files.add(n.file_path)
        file_count = len(files)

        if file_count > 8:
            score += 2
        elif file_count > 2:
            score += 1

        # Functions involved
        func_count = len([n for n in impact.all_nodes if n.kind in ("Function", "Test")])
        if func_count > 20:
            score += 2
        elif func_count > 5:
            score += 1
    else:
        # No targets found — assume larger scope
        score += 1

    # Community crossing
    comm_count = len(intent.target_communities)
    if comm_count > 3:
        score += 2
    elif comm_count > 1:
        score += 1

    # Task type complexity
    complex_types = {"refactor", "migration", "architecture"}
    medium_types = {"bug_fix", "feature"}
    if intent.task_type in complex_types:
        score += 2
    elif intent.task_type in medium_types:
        score += 1

    # Scope
    if intent.scope in ("cross_cutting", "architecture"):
        score += 2
    elif intent.scope == "module":
        score += 1

    # Classify
    if score <= 2:
        return "small"
    elif score <= 5:
        return "medium"
    else:
        return "big"
