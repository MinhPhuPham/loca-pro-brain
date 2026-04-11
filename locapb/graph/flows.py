"""Execution flow detection. Traces entry points through call chains to compute criticality."""

from __future__ import annotations

import json
import logging

from locapb.graph.store import GraphStore

logger = logging.getLogger(__name__)

# Patterns indicating entry points
ENTRY_POINT_PATTERNS = {
    "python": [
        "main", "__main__", "app", "create_app", "handler", "lambda_handler",
        "cli", "command", "run", "start", "serve",
    ],
    "typescript": [
        "main", "handler", "app", "server", "index", "default",
    ],
}

# Decorators that indicate entry points
ENTRY_DECORATORS = [
    "@app.route", "@app.get", "@app.post", "@app.put", "@app.delete",
    "@router.", "@api_view", "@click.command", "@click.group",
    "@pytest.fixture", "@celery.task",
]


def detect_entry_points(graph: GraphStore) -> list[str]:
    """Find entry point nodes (functions that start execution flows)."""
    entry_points: list[str] = []

    # Pattern 1: Functions with entry-point names
    all_patterns = []
    for patterns in ENTRY_POINT_PATTERNS.values():
        all_patterns.extend(patterns)

    for pattern in all_patterns:
        rows = graph.conn.execute(
            "SELECT qualified_name FROM nodes WHERE kind = 'Function' AND name = ?",
            (pattern,),
        ).fetchall()
        for r in rows:
            if r["qualified_name"] not in entry_points:
                entry_points.append(r["qualified_name"])

    # Pattern 2: Functions with route decorators
    rows = graph.conn.execute(
        "SELECT qualified_name, modifiers FROM nodes WHERE kind = 'Function' AND modifiers IS NOT NULL"
    ).fetchall()
    for r in rows:
        try:
            mods = json.loads(r["modifiers"])
            if isinstance(mods, list):
                for mod in mods:
                    if any(dec in str(mod) for dec in ENTRY_DECORATORS):
                        if r["qualified_name"] not in entry_points:
                            entry_points.append(r["qualified_name"])
        except (json.JSONDecodeError, TypeError):
            pass

    # Pattern 3: Functions with no callers (potential roots)
    if not entry_points:
        rows = graph.conn.execute("""
            SELECT n.qualified_name
            FROM nodes n
            WHERE n.kind = 'Function'
            AND n.qualified_name NOT IN (
                SELECT target_qualified FROM edges WHERE kind = 'CALLS'
            )
            AND n.name NOT LIKE 'test_%'
            AND n.name NOT LIKE '__%'
            LIMIT 20
        """).fetchall()
        for r in rows:
            entry_points.append(r["qualified_name"])

    return entry_points


def trace_flow(graph: GraphStore, entry_point: str, max_depth: int = 10) -> list[str]:
    """Trace a call chain from an entry point using BFS."""
    chain: list[str] = [entry_point]
    visited: set[str] = {entry_point}
    queue = [entry_point]
    depth = 0

    while queue and depth < max_depth:
        next_queue: list[str] = []
        for current in queue:
            callees = graph.conn.execute(
                "SELECT target_qualified FROM edges WHERE source_qualified = ? AND kind = 'CALLS'",
                (current,),
            ).fetchall()
            for r in callees:
                target = r["target_qualified"]
                # Only follow edges to known nodes
                node = graph.get_node(target)
                if node and target not in visited:
                    visited.add(target)
                    chain.append(target)
                    next_queue.append(target)

        queue = next_queue
        depth += 1

    return chain


def compute_criticality(graph: GraphStore, chain: list[str]) -> float:
    """Compute criticality score for a flow (0-1).

    Based on: chain length, max risk score, test coverage gaps.
    """
    if not chain:
        return 0.0

    # Factor 1: Chain length (longer = more critical)
    length_score = min(1.0, len(chain) / 10.0)

    # Factor 2: Max risk in chain
    max_risk = 0.0
    for qn in chain:
        node = graph.get_node(qn)
        if node:
            max_risk = max(max_risk, node.risk_score)

    # Factor 3: Untested nodes in chain
    untested = 0
    for qn in chain:
        tests = graph.get_tests_for(qn)
        if not tests:
            untested += 1
    untested_ratio = untested / max(len(chain), 1)

    criticality = (length_score * 0.3) + (max_risk * 0.4) + (untested_ratio * 0.3)
    return round(min(1.0, criticality), 3)


def detect_and_store_flows(graph: GraphStore) -> int:
    """Detect entry points, trace flows, compute criticality, and store in DB."""
    # Clear old flows
    graph.conn.execute("DELETE FROM flows")

    entry_points = detect_entry_points(graph)
    stored = 0

    for ep in entry_points:
        chain = trace_flow(graph, ep)
        if len(chain) < 2:
            continue  # Skip trivial flows

        criticality = compute_criticality(graph, chain)
        node = graph.get_node(ep)
        name = node.name if node else ep.split("::")[-1]

        cursor = graph.conn.execute(
            "INSERT INTO flows (name, entry_point, criticality, node_chain) VALUES (?, ?, ?, ?)",
            (name, ep, criticality, json.dumps(chain)),
        )
        flow_id = cursor.lastrowid

        # Populate flow_memberships (many-to-many node↔flow)
        for qn in chain:
            node_obj = graph.get_node(qn)
            if node_obj and flow_id:
                graph.conn.execute(
                    "INSERT OR IGNORE INTO flow_memberships (node_id, flow_id) VALUES (?, ?)",
                    (node_obj.id, flow_id),
                )

        stored += 1

    graph.conn.commit()
    return stored
