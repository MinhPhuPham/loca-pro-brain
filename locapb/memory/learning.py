"""Session learning loop — the critical path for locapb.

After code changes: git diff → map to graph nodes → local AI understands impact → write to memory.
Next session starts with context instead of re-reading code.

Flow:
  1. git diff → which files changed
  2. graph lookup → which functions/classes changed → who calls them → blast radius
  3. local AI (Ollama) reads diff + graph context → generates business understanding
  4. store to memory: documents (palace drawers), facts, decisions
  5. update graph (re-parse changed files)
  6. regenerate affected skill files
"""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locapb.core.providers import LLMProvider
from locapb.graph.store import GraphStore
from locapb.memory.hierarchy import classify_hall, classify_wing, compute_importance, infer_room
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import VectorBackend

logger = logging.getLogger(__name__)


@dataclass
class ChangeSummary:
    """Summary of what changed and what it means."""

    files_changed: list[str]
    functions_changed: list[str]
    functions_affected: list[str]  # callers/callees via graph BFS
    diff_text: str
    business_summary: str  # local AI generated or rule-based
    decisions_found: list[str]
    facts_found: list[str]


def learn_from_changes(
    repo_path: Path,
    graph: GraphStore,
    memory: MemoryStore,
    vectors: VectorBackend,
    provider: LLMProvider | None = None,
    since: str = "HEAD~1",
    session_id: str | None = None,
) -> dict:
    """Full session learning loop. THE core value of locapb.

    Steps:
    1. Git diff → changed files
    2. Map to graph → changed functions + blast radius
    3. Read diff content → understand what changed
    4. Local AI (if available) → generate business summary
    5. Store to memory: documents, facts, session summary
    6. Return stats

    This is what makes the NEXT session start with context
    instead of burning tokens re-reading code.
    """
    stats = {
        "files_changed": 0,
        "functions_changed": 0,
        "functions_affected": 0,
        "documents_stored": 0,
        "facts_stored": 0,
        "decisions_stored": 0,
        "summary_generated": False,
        "graph_updated": False,
    }

    # Step 1: Get changed files from git
    changed_files = _get_changed_files(repo_path, since)
    if not changed_files:
        return stats
    stats["files_changed"] = len(changed_files)

    # Step 2: Map changed LINES to exact FUNCTIONS (not just files)
    diff_ranges = _get_diff_ranges(repo_path, since)
    changed_nodes = []
    affected_nodes = []

    if diff_ranges:
        # Precise: match diff line ranges → function line ranges
        for file_path, ranges in diff_ranges.items():
            all_nodes = graph.get_nodes_by_file(file_path)
            for node in all_nodes:
                if node.line_start is None or node.line_end is None:
                    continue
                # Overlap check: node overlaps with any changed range
                for change_start, change_end in ranges:
                    if node.line_start <= change_end and node.line_end >= change_start:
                        changed_nodes.append(node)
                        break
    else:
        # Fallback: file-level (if diff parsing fails)
        for f in changed_files:
            nodes = graph.get_nodes_by_file(f)
            changed_nodes.extend(nodes)

    # Get blast radius — who calls the changed functions?
    if changed_nodes:
        targets = [n.qualified_name for n in changed_nodes if n.kind in ("Function", "Class")]
        if targets:
            impact = graph.get_impact_radius(targets[:20], depth=2, limit=100)
            affected_nodes = impact.backward + impact.forward  # callers + callees

    stats["functions_changed"] = len([n for n in changed_nodes if n.kind == "Function"])
    stats["functions_affected"] = len(affected_nodes)

    # Step 3: Read the actual diff
    diff_text = _get_diff_content(repo_path, since, max_lines=200)

    # Step 4: Generate business understanding
    changed_func_names = [n.name for n in changed_nodes if n.kind in ("Function", "Class")]
    affected_func_names = [n.name for n in affected_nodes[:20]]

    if provider:
        # Use local AI to understand the diff
        business_summary = _ai_understand_diff(
            provider, diff_text, changed_func_names, affected_func_names,
            changed_files,
        )
    else:
        # Rule-based summary (no LLM needed)
        business_summary = _rule_based_summary(
            changed_files, changed_func_names, affected_func_names,
        )

    # Step 5: Store to memory

    # Store session document (the full change context)
    if business_summary:
        room = infer_room(business_summary)
        doc_id = memory.store_document(
            content=business_summary,
            wing="workspace",
            room=room,
            hall="history",
            source="session_learning",
            importance=compute_importance("decision", 0.8),
        )
        vectors.upsert(
            id=f"session_{doc_id}",
            document=business_summary,
            metadata={
                "wing": "workspace", "hall": "history", "room": room,
                "type": "session_summary", "status": "active",
            },
        )
        stats["documents_stored"] += 1
        stats["summary_generated"] = True

    # Store facts about what changed (CAPPED to prevent unbounded growth)
    # Sort by risk so we remember the most important changes
    important_changed = sorted(
        [n for n in changed_nodes if n.kind in ("Function", "Class")],
        key=lambda n: n.risk_score,
        reverse=True,
    )[:10]  # Cap: top-10 changed functions by risk

    for node in important_changed:
        memory.store_fact_with_invalidation(
            subject=node.name,
            predicate="was_modified_in",
            object=", ".join(changed_files[:3]),
            confidence=1.0,
        )
        stats["facts_stored"] += 1

    # Store affected-by relationships (CAPPED: top-5 affected × top-3 changed)
    important_affected = sorted(
        [n for n in affected_nodes if n.kind in ("Function", "Class")],
        key=lambda n: n.risk_score,
        reverse=True,
    )[:5]

    for node in important_affected:
        for changed in important_changed[:3]:
            memory.store_fact_with_invalidation(
                subject=node.name,
                predicate="affected_by_change_to",
                object=changed.name,
                confidence=0.8,
            )
            stats["facts_stored"] += 1

    # Prune old session facts (keep only last 30 days of affected_by facts)
    memory.conn.execute("""
        UPDATE facts SET valid_to = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE predicate IN ('was_modified_in', 'affected_by_change_to')
          AND valid_to IS NULL
          AND valid_from < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-30 days')
    """)
    memory.conn.commit()

    # Step 6: Update graph (incremental re-parse)
    from locapb.core.config import load_config
    from locapb.graph.incremental import incremental_update

    config = load_config(workspace_path=repo_path)
    inc_stats = incremental_update(repo_path, graph, config, since=since)
    if inc_stats["parsed"] > 0:
        stats["graph_updated"] = True

        # Re-run resolver on affected edges
        from locapb.graph.resolver import resolve_calls
        resolve_calls(graph)

    # Log prompt for the session
    memory.log_prompt(
        user_input=f"[session_learning] {len(changed_files)} files changed: {', '.join(changed_files[:5])}",
        session_id=session_id,
        task_type="session_learning",
        files_touched=changed_files,
        nodes_involved=[n.qualified_name for n in changed_nodes[:20]],
    )

    logger.info(
        "Session learning: %d files, %d functions changed, %d affected, %d docs stored",
        stats["files_changed"], stats["functions_changed"],
        stats["functions_affected"], stats["documents_stored"],
    )
    return stats


def _get_diff_ranges(repo_path: Path, since: str) -> dict[str, list[tuple[int, int]]]:
    """Parse git diff for exact line ranges per file (CRG pattern).

    Returns: {file_path: [(start_line, end_line), ...]}
    """
    import re
    try:
        result = subprocess.run(
            ["git", "diff", "--unified=0", since],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return {}
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return {}

    ranges: dict[str, list[tuple[int, int]]] = {}
    current_file = None

    for line in result.stdout.split("\n"):
        # File header: +++ b/locapb/graph/parser.py
        if line.startswith("+++ b/"):
            current_file = line[6:]
        # Hunk header: @@ -42,3 +42,5 @@
        elif line.startswith("@@") and current_file:
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if match:
                start = int(match.group(1))
                count = int(match.group(2)) if match.group(2) else 1
                end = start + max(count - 1, 0)
                ranges.setdefault(current_file, []).append((start, end))

    return ranges


def _get_changed_files(repo_path: Path, since: str) -> list[str]:
    """Get changed files from git diff."""
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", since],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return [f for f in result.stdout.strip().split("\n") if f]
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    # Also check staged changes
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", "--cached"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            staged = [f for f in result.stdout.strip().split("\n") if f]
            return staged
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    return []


def _get_diff_content(repo_path: Path, since: str, max_lines: int = 200) -> str:
    """Get the actual diff content (what changed)."""
    try:
        result = subprocess.run(
            ["git", "diff", "--stat", since],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
        )
        stat = result.stdout.strip() if result.returncode == 0 else ""

        result = subprocess.run(
            ["git", "diff", "--no-color", "-U3", since],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            lines = result.stdout.split("\n")
            diff = "\n".join(lines[:max_lines])
            return f"{stat}\n\n{diff}"
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return ""


def _ai_understand_diff(
    provider: LLMProvider,
    diff_text: str,
    changed_funcs: list[str],
    affected_funcs: list[str],
    changed_files: list[str],
) -> str:
    """Use local AI to understand what the diff means for the project."""
    prompt = f"""Analyze this code change and write a concise summary (3-5 sentences) for a developer who will work on this project next:

Files changed: {', '.join(changed_files[:5])}
Functions modified: {', '.join(changed_funcs[:10])}
Functions affected (callers/callees): {', '.join(affected_funcs[:10])}

Diff:
{diff_text[:2000]}

Write:
1. WHAT changed (1 sentence)
2. WHY it matters — what business logic/flow is affected (1-2 sentences)
3. WHAT to watch out for next time (1 sentence)

Be specific. Use function names. No generic statements."""

    response = provider.generate_sync(
        prompt=prompt,
        system="You are a senior developer writing concise session notes. Be specific about function names and business impact.",
        max_tokens=300,
        temperature=0.3,
    )

    if response:
        return response.text
    return _rule_based_summary(changed_files, changed_funcs, affected_funcs)


def _rule_based_summary(
    changed_files: list[str],
    changed_funcs: list[str],
    affected_funcs: list[str],
) -> str:
    """Generate a summary without LLM (rule-based fallback)."""
    parts = []

    if changed_funcs:
        parts.append(f"Modified: {', '.join(changed_funcs[:5])}")
    if changed_files:
        parts.append(f"in {', '.join(changed_files[:3])}")
    if affected_funcs:
        parts.append(f"Affects: {', '.join(affected_funcs[:5])}")

    if not parts:
        return f"Changed {len(changed_files)} files"

    return ". ".join(parts) + "."
