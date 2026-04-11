"""GRAPH_REPORT.md generator — human+LLM-readable audit trail (from graphify pattern)."""

from __future__ import annotations

from pathlib import Path

from locapb.core.tokens import truncate_to_tokens
from locapb.graph.god_nodes import get_god_nodes
from locapb.graph.store import GraphStore


def generate_graph_report(graph: GraphStore, skills_dir: Path) -> bool:
    """Generate GRAPH_REPORT.md as a comprehensive audit trail."""
    stats = graph.get_stats()
    langs = graph.get_language_distribution()
    communities = graph.get_all_communities()
    god_nodes = get_god_nodes(graph, top_n=10)

    lines = ["# Graph Report", ""]

    # 1. Corpus Stats
    lines.append("## 1. Corpus Stats")
    lines.append(f"- Files: {stats['total_files']}")
    lines.append(f"- Nodes: {stats['total_nodes']}")
    lines.append(f"- Edges: {stats['total_edges']}")
    if langs:
        lines.append(f"- Languages: {', '.join(f'{l} ({c})' for l, c in langs.items())}")
    lines.append(f"- Functions: {stats['nodes_by_kind'].get('Function', 0)}")
    lines.append(f"- Classes: {stats['nodes_by_kind'].get('Class', 0)}")
    lines.append(f"- Tests: {stats['nodes_by_kind'].get('Test', 0)}")
    lines.append("")

    # 2. Architecture Map
    lines.append("## 2. Architecture Map")
    if communities:
        for c in communities[:15]:
            lines.append(f"- **{c.name}** — {c.size} nodes (cohesion: {c.cohesion:.2f})")
    else:
        lines.append("No communities detected.")
    lines.append("")

    # 3. God Nodes
    lines.append("## 3. God Nodes (most connected)")
    if god_nodes:
        for g in god_nodes:
            lines.append(f"- `{g['name']}` ({g['kind']}) — {g['degree']} connections, "
                        f"risk: {g['risk_score']:.2f} | {g['file_path']}")
    else:
        lines.append("No god nodes detected.")
    lines.append("")

    # 4. Risk Zones
    lines.append("## 4. Risk Zones")
    rows = graph.conn.execute(
        "SELECT qualified_name, risk_score, file_path FROM nodes WHERE risk_score > 0.3 ORDER BY risk_score DESC LIMIT 10"
    ).fetchall()
    for r in rows:
        lines.append(f"- `{r['qualified_name'].split('::')[-1]}` — risk: {r['risk_score']:.2f} | {r['file_path']}")
    lines.append("")

    # 5. Test Coverage Gaps
    lines.append("## 5. Test Coverage Gaps")
    untested = graph.conn.execute("""
        SELECT n.name, n.file_path FROM nodes n
        WHERE n.kind = 'Function'
        AND n.qualified_name NOT IN (SELECT target_qualified FROM edges WHERE kind = 'TESTED_BY')
        LIMIT 15
    """).fetchall()
    lines.append(f"{len(untested)}+ untested functions")
    for r in untested[:10]:
        lines.append(f"- `{r['name']}` ({r['file_path']})")
    lines.append("")

    # 6. Ambiguous Edges
    lines.append("## 6. Edge Confidence")
    for conf in ("EXTRACTED", "INFERRED", "AMBIGUOUS"):
        count = graph.conn.execute(
            "SELECT COUNT(*) FROM edges WHERE confidence = ?", (conf,)
        ).fetchone()[0]
        lines.append(f"- {conf}: {count}")
    lines.append("")

    # 7. Knowledge Gaps
    lines.append("## 7. Knowledge Gaps")
    isolated = graph.conn.execute("""
        SELECT n.qualified_name FROM nodes n
        WHERE n.kind = 'Function'
        AND n.qualified_name NOT IN (SELECT source_qualified FROM edges)
        AND n.qualified_name NOT IN (SELECT target_qualified FROM edges)
        LIMIT 10
    """).fetchall()
    if isolated:
        lines.append(f"{len(isolated)} isolated nodes:")
        for r in isolated:
            lines.append(f"- `{r['qualified_name']}`")
    else:
        lines.append("No isolated nodes.")

    content = "\n".join(lines)
    out_path = skills_dir / "GRAPH_REPORT.md"
    out_path.write_text(truncate_to_tokens(content, 1000))
    return True
