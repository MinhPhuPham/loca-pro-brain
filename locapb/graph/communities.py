"""Community detection for code graph. File-based fallback clustering.

Uses directory structure as natural community boundaries.
Optionally uses igraph/graspologic for Leiden/Louvain when available.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

from locapb.graph.store import GraphStore

logger = logging.getLogger(__name__)


def detect_communities_file_based(graph: GraphStore) -> int:
    """Assign communities based on top-level directory structure.

    Simple but effective: files in the same directory likely belong together.
    Returns the number of communities created.
    """
    # Get all files and their nodes
    file_paths = graph.get_all_file_paths()
    if not file_paths:
        return 0

    # Group by top-level directory
    dir_groups: dict[str, list[str]] = defaultdict(list)
    for fp in file_paths:
        parts = Path(fp).parts
        dir_name = parts[0] if len(parts) > 1 else "root"
        dir_groups[dir_name].append(fp)

    # Create communities
    community_id = 0
    for dir_name, files in sorted(dir_groups.items(), key=lambda x: -len(x[1])):
        community_id += 1

        # Assign community_id to all nodes in these files
        for fp in files:
            graph.conn.execute(
                "UPDATE nodes SET community_id = ? WHERE file_path = ?",
                (community_id, fp),
            )

        # Compute cohesion: ratio of internal edges to total edges
        file_set = set(files)
        nodes_in_community = graph.conn.execute(
            "SELECT qualified_name FROM nodes WHERE community_id = ?",
            (community_id,),
        ).fetchall()
        qnames = {r["qualified_name"] for r in nodes_in_community}

        internal_edges = 0
        total_edges = 0
        for qn in qnames:
            edges = graph.conn.execute(
                "SELECT target_qualified FROM edges WHERE source_qualified = ?",
                (qn,),
            ).fetchall()
            for e in edges:
                total_edges += 1
                if e["target_qualified"] in qnames:
                    internal_edges += 1

        cohesion = internal_edges / max(total_edges, 1)

        graph.upsert_community(
            community_id=community_id,
            name=dir_name,
            label=f"{dir_name}/ ({len(files)} files)",
            cohesion=cohesion,
        )

    graph.conn.commit()
    return community_id


def detect_communities(graph: GraphStore) -> int:
    """Detect communities. Tries Leiden/Louvain, falls back to file-based."""
    try:
        return _detect_communities_leiden(graph)
    except ImportError:
        logger.debug("igraph/graspologic not available, using file-based clustering")
    return detect_communities_file_based(graph)


def _detect_communities_leiden(graph: GraphStore) -> int:
    """Leiden community detection using igraph. Requires: pip install igraph"""
    import igraph as ig

    # Build igraph from edges
    nodes_rows = graph.conn.execute(
        "SELECT qualified_name FROM nodes WHERE kind IN ('Function', 'Class')"
    ).fetchall()
    node_names = [r["qualified_name"] for r in nodes_rows]
    name_to_idx = {name: i for i, name in enumerate(node_names)}

    edges = []
    edge_rows = graph.conn.execute(
        "SELECT source_qualified, target_qualified FROM edges WHERE kind IN ('CALLS', 'IMPORTS_FROM')"
    ).fetchall()
    for r in edge_rows:
        src = name_to_idx.get(r["source_qualified"])
        tgt = name_to_idx.get(r["target_qualified"])
        if src is not None and tgt is not None:
            edges.append((src, tgt))

    if not edges:
        return detect_communities_file_based(graph)

    g = ig.Graph(n=len(node_names), edges=edges, directed=True)
    membership = g.community_leiden(objective_function="modularity")

    # Assign communities
    for i, comm_id in enumerate(membership.membership):
        graph.conn.execute(
            "UPDATE nodes SET community_id = ? WHERE qualified_name = ?",
            (comm_id + 1, node_names[i]),
        )

    # Create community records
    num_communities = max(membership.membership) + 1 if membership.membership else 0
    for cid in range(num_communities):
        members = [node_names[i] for i, c in enumerate(membership.membership) if c == cid]
        graph.upsert_community(
            community_id=cid + 1,
            name=f"cluster_{cid}",
            label=f"Leiden cluster {cid} ({len(members)} nodes)",
            cohesion=membership.modularity if hasattr(membership, 'modularity') else 0.0,
        )

    graph.conn.commit()
    return num_communities
