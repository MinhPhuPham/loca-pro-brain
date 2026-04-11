"""God nodes detection — top-N most-connected REAL entities by degree.

From graphify pattern. Excludes File nodes and CONTAINS-only stubs.
Seeds ARCHITECTURE.md generation + locapb_graph_god_nodes MCP tool.
"""

from __future__ import annotations

from locapb.graph.store import GraphStore


def get_god_nodes(graph: GraphStore, top_n: int = 10) -> list[dict]:
    """Top-N most-connected entities by degree (excluding File nodes and CONTAINS-only).

    Returns list of dicts: {qualified_name, name, kind, file_path, risk_score, degree}
    """
    rows = graph.conn.execute("""
        SELECT n.qualified_name, n.name, n.kind, n.file_path, n.risk_score,
               COUNT(DISTINCT e.id) as degree
        FROM nodes n
        JOIN edges e ON (e.source_qualified = n.qualified_name
                        OR e.target_qualified = n.qualified_name)
        WHERE n.kind IN ('Function', 'Class')
          AND e.kind != 'CONTAINS'
        GROUP BY n.qualified_name
        HAVING degree > 1
        ORDER BY degree DESC
        LIMIT ?
    """, (top_n,)).fetchall()

    return [
        {
            "qualified_name": r["qualified_name"],
            "name": r["name"],
            "kind": r["kind"],
            "file_path": r["file_path"],
            "risk_score": r["risk_score"],
            "degree": r["degree"],
        }
        for r in rows
    ]
