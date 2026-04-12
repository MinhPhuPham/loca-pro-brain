"""Cross-file call resolution. Resolves dangling call targets to their qualified names.

Post-parse pass that uses FTS lookup + import context to match unresolved
call targets (e.g., "process_payment") to their actual nodes
(e.g., "payments/service.py::PaymentService::process_payment").

Also assigns confidence levels: EXTRACTED / INFERRED / AMBIGUOUS.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from locapb.graph.store import GraphStore

logger = logging.getLogger(__name__)


def resolve_calls(graph: GraphStore) -> dict:
    """Resolve unresolved CALLS edges to their qualified node targets.

    Algorithm:
    1. Find all CALLS edges where target is NOT a known qualified_name
    2. For each unresolved target:
       a. Extract the short name (last segment of dotted path)
       b. FTS5 search for nodes matching that name
       c. Score candidates by context: same-file, imported-module, same-community
       d. Update edge with best match + confidence level
    3. Return stats: {resolved, inferred, ambiguous, unresolvable}

    Returns: stats dict
    """
    stats = {"total_unresolved": 0, "resolved": 0, "inferred": 0, "ambiguous": 0, "unresolvable": 0}

    # Step 1: Find all unresolved CALLS edges
    unresolved = graph.conn.execute("""
        SELECT e.id, e.source_qualified, e.target_qualified, e.line
        FROM edges e
        WHERE e.kind = 'CALLS'
          AND e.target_qualified NOT IN (SELECT qualified_name FROM nodes)
    """).fetchall()

    stats["total_unresolved"] = len(unresolved)
    if not unresolved:
        return stats

    # Cap at 5000 to prevent O(N²) blowup on huge repos
    if len(unresolved) > 5000:
        logger.warning("Capping resolver at 5000 edges (total: %d)", len(unresolved))
        unresolved = unresolved[:5000]

    # Pre-build lookup indexes for speed
    # Map: short name → list of qualified_names
    name_index: dict[str, list[str]] = defaultdict(list)
    rows = graph.conn.execute("SELECT qualified_name, name, file_path FROM nodes WHERE kind != 'File'").fetchall()
    for r in rows:
        name_index[r["name"].lower()].append(r["qualified_name"])

    # Map: file_path → set of imported modules/names
    file_imports: dict[str, set[str]] = defaultdict(set)
    import_rows = graph.conn.execute(
        "SELECT source_qualified, target_qualified FROM edges WHERE kind = 'IMPORTS_FROM'"
    ).fetchall()
    for r in import_rows:
        file_imports[r["source_qualified"]].add(r["target_qualified"].lower())

    # Map: qualified_name → file_path
    qname_to_file: dict[str, str] = {}
    for r in rows:
        qname_to_file[r["qualified_name"]] = r["file_path"]

    # Map: qualified_name → community_id
    qname_to_community: dict[str, int | None] = {}
    comm_rows = graph.conn.execute("SELECT qualified_name, community_id FROM nodes").fetchall()
    for r in comm_rows:
        qname_to_community[r["qualified_name"]] = r["community_id"]

    # Step 2: Resolve each unresolved edge
    updates: list[tuple[str, str, int]] = []  # (new_target, confidence, edge_id)

    for edge in unresolved:
        source_qn = edge["source_qualified"]
        target_raw = edge["target_qualified"]
        edge_id = edge["id"]

        # Extract short name for matching
        short_name = _extract_short_name(target_raw)
        if not short_name or len(short_name) < 2:
            stats["unresolvable"] += 1
            continue

        # Find candidates by short name
        candidates = name_index.get(short_name.lower(), [])
        if not candidates:
            # Try with the full target as a search
            candidates = _fts_search_candidates(graph, short_name)

        if not candidates:
            stats["unresolvable"] += 1
            # Mark as AMBIGUOUS
            graph.conn.execute(
                "UPDATE edges SET confidence = 'AMBIGUOUS' WHERE id = ?", (edge_id,)
            )
            stats["ambiguous"] += 1
            continue

        # Score candidates by context
        source_file = _get_file_for_qname(source_qn, qname_to_file)
        # Collect imports from BOTH file-level AND function-level
        source_imports: set[str] = set()
        if source_file:
            source_imports.update(file_imports.get(source_file, set()))
        # Also check function's own imports (lazy imports inside function body)
        source_imports.update(file_imports.get(source_qn, set()))
        # Walk up the qualified name chain for parent imports
        parts = source_qn.split("::")
        for i in range(len(parts)):
            parent = "::".join(parts[:i+1])
            source_imports.update(file_imports.get(parent, set()))
        source_community = qname_to_community.get(source_qn)

        scored = []
        for cand_qn in candidates:
            score = _score_candidate(
                cand_qn, source_file, source_imports, source_community,
                target_raw, qname_to_file, qname_to_community,
            )
            scored.append((cand_qn, score))

        scored.sort(key=lambda x: -x[1])
        best_qn, best_score = scored[0]

        if best_score >= 0.8:
            # Strong match
            updates.append((best_qn, "EXTRACTED", edge_id))
            stats["resolved"] += 1
        elif best_score >= 0.4 and len(scored) == 1:
            # Single candidate, moderate score
            updates.append((best_qn, "INFERRED", edge_id))
            stats["inferred"] += 1
        elif best_score >= 0.4:
            # Multiple candidates, pick best but mark as inferred
            updates.append((best_qn, "INFERRED", edge_id))
            stats["inferred"] += 1
        else:
            # Low confidence
            graph.conn.execute(
                "UPDATE edges SET confidence = 'AMBIGUOUS' WHERE id = ?", (edge_id,)
            )
            stats["ambiguous"] += 1

    # Step 3: Batch update resolved edges (handle UNIQUE constraint collisions)
    for new_target, confidence, edge_id in updates:
        # Check if this would create a duplicate (same source→target→kind)
        source = graph.conn.execute("SELECT source_qualified, kind FROM edges WHERE id = ?", (edge_id,)).fetchone()
        if source:
            existing = graph.conn.execute(
                "SELECT id FROM edges WHERE source_qualified = ? AND target_qualified = ? AND kind = ?",
                (source["source_qualified"], new_target, source["kind"]),
            ).fetchone()
            if existing:
                # Duplicate — delete the unresolved edge instead
                graph.conn.execute("DELETE FROM edges WHERE id = ?", (edge_id,))
                continue

        graph.conn.execute(
            "UPDATE edges SET target_qualified = ?, confidence = ? WHERE id = ?",
            (new_target, confidence, edge_id),
        )

    graph.conn.commit()

    logger.info(
        "Call resolution: %d total, %d resolved, %d inferred, %d ambiguous, %d unresolvable",
        stats["total_unresolved"], stats["resolved"], stats["inferred"],
        stats["ambiguous"], stats["unresolvable"],
    )
    return stats


def _extract_short_name(target: str) -> str:
    """Extract the short function/class name from a call target.

    Examples:
      "self.stripe.charge" → "charge"
      "process_payment" → "process_payment"
      "PaymentService" → "PaymentService"
      "os.path.join" → "join"
      "', '.join" → "join"
    """
    # Remove self. prefix
    target = target.removeprefix("self.")

    # Get last segment of dotted path
    parts = target.split(".")
    name = parts[-1].strip()

    # Clean up non-identifier characters
    if not name.isidentifier():
        # Try to extract identifier
        import re
        match = re.search(r"([a-zA-Z_]\w+)", name)
        if match:
            name = match.group(1)
        else:
            return ""

    return name


def _get_file_for_qname(qn: str, qname_to_file: dict[str, str]) -> str | None:
    """Get file_path for a qualified name, walking up the :: chain."""
    if qn in qname_to_file:
        return qname_to_file[qn]
    # Try parent (file-level node)
    parts = qn.split("::")
    while parts:
        parent = "::".join(parts)
        if parent in qname_to_file:
            return qname_to_file[parent]
        parts.pop()
    return None


def _fts_search_candidates(graph: GraphStore, name: str) -> list[str]:
    """FTS5 search for candidate nodes by name."""
    try:
        rows = graph.conn.execute(
            """SELECT n.qualified_name FROM nodes n
               JOIN nodes_fts f ON n.id = f.rowid
               WHERE nodes_fts MATCH ? AND n.kind != 'File'
               LIMIT 10
            """,
            (f'"{name}"',),
        ).fetchall()
        return [r["qualified_name"] for r in rows]
    except Exception:
        return []


def _score_candidate(
    cand_qn: str,
    source_file: str | None,
    source_imports: set[str],
    source_community: int | None,
    target_raw: str,
    qname_to_file: dict[str, str],
    qname_to_community: dict[str, int | None],
) -> float:
    """Score a candidate match by context.

    Scoring:
      same-file match:         1.0
      imported-module match:   0.8
      same-community match:    0.5
      dotted-prefix match:     0.6
      name-only match:         0.3
    """
    score = 0.3  # Base: name-only match

    cand_file = qname_to_file.get(cand_qn)
    cand_community = qname_to_community.get(cand_qn)

    # Same file? Highest confidence
    if source_file and cand_file and source_file == cand_file:
        score = max(score, 1.0)

    # Imported module? Check if source file imports the candidate's module
    if source_imports and cand_file:
        module_name = cand_file.replace("/", ".").removesuffix(".py").removesuffix(".ts").removesuffix(".js")
        file_stem = cand_file.split("/")[-1].removesuffix(".py").removesuffix(".ts").removesuffix(".js")
        if module_name.lower() in source_imports or file_stem.lower() in source_imports:
            score = max(score, 0.8)

    # Same community?
    if source_community is not None and cand_community is not None and source_community == cand_community:
        score = max(score, 0.5)

    # Dotted prefix match? e.g., target "self.stripe.charge" → candidate has "stripe" in path
    if "." in target_raw:
        prefix = target_raw.split(".")[0].lower().removeprefix("self")
        if prefix and prefix in cand_qn.lower():
            score = max(score, 0.6)

    return score
