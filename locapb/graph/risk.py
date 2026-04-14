"""5-factor risk scoring for code graph nodes.

Factors (from spec):
- callers (0.25): more callers = higher blast radius
- test_coverage (0.25): untested = higher risk
- security (0.15): handles auth/payments/secrets = higher risk
- flows (0.15): on critical execution path = higher risk
- community_crossing (0.20): called across communities = higher risk
"""

from __future__ import annotations

import re

from locapb.graph.store import GraphStore

SECURITY_PATTERNS = [
    r"auth", r"login", r"password", r"secret", r"token", r"key",
    r"credential", r"session", r"permission", r"encrypt", r"decrypt",
    r"payment", r"charge", r"refund", r"billing", r"stripe",
    r"sql", r"query", r"inject", r"sanitize", r"escape",
    r"admin", r"sudo", r"root", r"privilege",
]


def compute_risk_scores(graph: GraphStore, weights: dict | None = None) -> dict[str, float]:
    """Compute risk scores for all Function/Class nodes. Returns {qualified_name: score}."""
    w = weights or {
        "callers": 0.25,
        "test_coverage": 0.25,
        "security": 0.15,
        "flows": 0.15,
        "community_crossing": 0.20,
    }

    scores: dict[str, float] = {}

    # Pre-compute caller counts for all nodes
    caller_counts = {}
    rows = graph.conn.execute(
        "SELECT target_qualified, COUNT(*) as cnt FROM edges WHERE kind = 'CALLS' GROUP BY target_qualified"
    ).fetchall()
    for r in rows:
        caller_counts[r["target_qualified"]] = r["cnt"]
    max_callers = max(caller_counts.values()) if caller_counts else 1

    # Pre-compute test coverage (transitive: 3 hops via call graph)
    tested_nodes = set()
    # Direct TESTED_BY edges
    test_edges = graph.conn.execute(
        "SELECT target_qualified FROM edges WHERE kind = 'TESTED_BY'"
    ).fetchall()
    for r in test_edges:
        tested_nodes.add(r["target_qualified"])
    # Transitive: functions called BY directly-tested functions are also covered
    for tested_qn in list(tested_nodes):
        transitive = graph.conn.execute(
            """WITH RECURSIVE reach(qn, depth) AS (
                   SELECT ?, 0
                   UNION
                   SELECT e.target_qualified, r.depth + 1
                   FROM reach r JOIN edges e ON e.source_qualified = r.qn
                   WHERE r.depth < 3 AND e.kind = 'CALLS'
                     AND e.target_qualified IN (SELECT qualified_name FROM nodes)
               )
               SELECT DISTINCT qn FROM reach WHERE depth > 0
            """,
            (tested_qn,),
        ).fetchall()
        for r in transitive:
            tested_nodes.add(r["qn"])

    # Pre-compute flow membership
    flow_nodes = set()
    flow_rows = graph.conn.execute("SELECT node_chain FROM flows").fetchall()
    import json
    for r in flow_rows:
        try:
            chain = json.loads(r["node_chain"])
            flow_nodes.update(chain)
        except (json.JSONDecodeError, TypeError):
            pass

    # Pre-compute community crossing
    cross_community = {}
    edges_with_community = graph.conn.execute("""
        SELECT e.target_qualified, n1.community_id as src_comm, n2.community_id as tgt_comm
        FROM edges e
        JOIN nodes n1 ON n1.qualified_name = e.source_qualified
        JOIN nodes n2 ON n2.qualified_name = e.target_qualified
        WHERE e.kind = 'CALLS' AND n1.community_id IS NOT NULL AND n2.community_id IS NOT NULL
    """).fetchall()
    for r in edges_with_community:
        if r["src_comm"] != r["tgt_comm"]:
            cross_community[r["target_qualified"]] = cross_community.get(r["target_qualified"], 0) + 1

    # Score each node
    nodes = graph.conn.execute(
        "SELECT qualified_name, name, kind FROM nodes WHERE kind IN ('Function', 'Class')"
    ).fetchall()

    for node in nodes:
        qn = node["qualified_name"]
        name = node["name"].lower()

        # Factor 1: Callers (0-1)
        callers = caller_counts.get(qn, 0)
        caller_score = min(1.0, callers / max(max_callers, 1))

        # Factor 2: Test coverage (0 = tested, 1 = untested)
        test_score = 0.0 if qn in tested_nodes else 1.0

        # Factor 3: Security sensitivity (0 or 1)
        security_score = 1.0 if any(re.search(p, name) for p in SECURITY_PATTERNS) else 0.0

        # Factor 4: Flow participation (0 or 1)
        flow_score = 1.0 if qn in flow_nodes else 0.0

        # Factor 5: Community crossing (0-1)
        crossings = cross_community.get(qn, 0)
        crossing_score = min(1.0, crossings / 3.0)

        # Weighted sum
        risk = (
            w["callers"] * caller_score
            + w["test_coverage"] * test_score
            + w["security"] * security_score
            + w["flows"] * flow_score
            + w["community_crossing"] * crossing_score
        )
        risk = round(min(1.0, max(0.0, risk)), 3)
        scores[qn] = risk

    return scores


def update_risk_scores(graph: GraphStore, weights: dict | None = None) -> int:
    """Compute and persist risk scores for all nodes. Returns count updated."""
    scores = compute_risk_scores(graph, weights)

    for qn, risk in scores.items():
        graph.conn.execute(
            "UPDATE nodes SET risk_score = ? WHERE qualified_name = ?",
            (risk, qn),
        )

    graph.conn.commit()
    return len(scores)
