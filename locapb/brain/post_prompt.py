"""Post-prompt learning loop. Fires after every AI agent interaction.

Automatic, fast (<200ms rule-based), and correct (confidence >= 0.7).
Extracts decisions, entities, facts → reinforces patterns → triggers skill regen.
"""

from __future__ import annotations

import logging

from locapb.graph.store import GraphStore
from locapb.memory.extractor import extract_all
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import VectorBackend

logger = logging.getLogger(__name__)


def post_prompt_learning(
    user_input: str,
    tool_outputs: list[dict] | None = None,
    files_changed: list[str] | None = None,
    session_id: str | None = None,
    memory: MemoryStore | None = None,
    graph: GraphStore | None = None,
    vectors: VectorBackend | None = None,
) -> dict:
    """Called after each prompt cycle completes.

    Steps:
    1. Log prompt metadata
    2. Extract decisions (rule-based, confidence >= 0.7)
    3. Extract entities (people, services, tools)
    4. Extract temporal facts (subject-predicate-object)
    5. Detect outcome → reinforce/weaken patterns
    6. Check skill regeneration trigger (every 5 prompts)

    Returns stats dict.
    """
    if not memory:
        return {"skipped": True, "reason": "no memory store"}

    stats = {
        "decisions_extracted": 0,
        "decisions_superseded": 0,
        "entities_extracted": 0,
        "facts_extracted": 0,
        "facts_invalidated": 0,
        "outcome": "pending",
        "patterns_updated": 0,
        "skill_regen_triggered": False,
    }

    # Step 1: Log the prompt
    nodes_involved = []
    if graph and files_changed:
        for f in files_changed:
            nodes = graph.get_nodes_by_file(f)
            nodes_involved.extend(n.qualified_name for n in nodes)

    extraction = extract_all(user_input, tool_outputs)

    prompt_id = memory.log_prompt(
        user_input=user_input,
        session_id=session_id,
        files_touched=files_changed,
        nodes_involved=nodes_involved[:20],
    )

    # Step 2: Store extracted decisions (with hierarchy + duplicate detection)
    from locapb.memory.hierarchy import (
        infer_room, classify_wing, classify_hall,
        compute_importance, check_duplicate,
    )

    for d in extraction.decisions:
        wing = classify_wing()
        room = infer_room(d.decision)
        hall = classify_hall("decision")

        # Duplicate detection: skip if >90% similar exists in same wing/room
        if vectors and check_duplicate(d.decision, wing, room, vectors):
            continue

        # Check for superseding
        existing = memory.find_decision_by_topic(d.topic)
        if existing and existing.decision != d.decision:
            memory.supersede_decision(existing.id)
            stats["decisions_superseded"] += 1
            if vectors:
                vectors.update_metadata(f"decision_{existing.id}", {"status": "superseded"})

        importance = compute_importance("decision", d.confidence, d.category)

        dec_id = memory.store_decision(
            topic=d.topic,
            category=d.category,
            decision=d.decision,
            rationale=d.rationale,
            confidence=d.confidence,
            importance=importance,
        )

        if vectors:
            vectors.upsert(
                id=f"decision_{dec_id}",
                document=d.decision,
                metadata={
                    "wing": wing,
                    "hall": hall,
                    "room": room,
                    "type": "decision",
                    "topic": d.topic,
                    "category": d.category,
                    "status": "active",
                    "importance": importance,
                },
            )
        stats["decisions_extracted"] += 1

    # Step 3: Store extracted entities
    for e in extraction.entities:
        memory.upsert_entity(name=e.name, kind=e.kind, properties=e.properties)
        stats["entities_extracted"] += 1

    # Step 4: Store extracted facts
    for f in extraction.facts:
        existing_fact = memory.find_fact(f.subject, f.predicate)
        if existing_fact and existing_fact.object != f.object:
            memory.invalidate_fact(existing_fact.id)
            stats["facts_invalidated"] += 1

        fact_id = memory.store_fact(
            subject=f.subject,
            predicate=f.predicate,
            object=f.object,
            confidence=f.confidence,
            source_doc=None,
        )

        if vectors:
            vectors.upsert(
                id=f"fact_{fact_id}",
                document=f"{f.subject} {f.predicate} {f.object}",
                metadata={"type": "fact", "subject": f.subject, "status": "active"},
            )
        stats["facts_extracted"] += 1

    # Step 5: Detect outcome and reinforce/weaken patterns
    outcome = extraction.outcome
    stats["outcome"] = outcome

    if outcome != "pending":
        memory.update_prompt_outcome(prompt_id, outcome)

        # Get recent prompt's task_type to find matching patterns
        recent = memory.get_recent_prompts(limit=1)
        if recent and recent[0].task_type:
            task_type = recent[0].task_type
            patterns = memory.get_patterns(task_type=task_type)

            for p in patterns:
                if outcome == "success":
                    new_eff = min(1.0, p.effectiveness + 0.1)
                elif outcome == "failed":
                    new_eff = max(0.0, p.effectiveness - 0.15)
                else:
                    new_eff = p.effectiveness  # partial → no change

                memory.update_pattern(p.id, effectiveness=new_eff, hit_count=p.hit_count + 1)
                stats["patterns_updated"] += 1

                # Auto-archive ineffective patterns
                if new_eff < 0.2 and p.hit_count >= 5:
                    memory.archive_pattern(p.id)
                    logger.info("Auto-archived ineffective pattern: %s", p.pattern)

    # Step 6: Check skill regeneration trigger
    prompt_count = memory.get_prompt_count_since_last_regen()
    if prompt_count >= 5 or stats["decisions_extracted"] > 0:
        stats["skill_regen_triggered"] = True
        logger.info("Skill regeneration triggered (prompts=%d, new_decisions=%d)",
                    prompt_count, stats["decisions_extracted"])

    return stats
