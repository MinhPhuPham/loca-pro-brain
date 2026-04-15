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

SKIP_NAMES = {"__init__", "close", "get", "set", "main", "run", "test", "setup", "to_dict", "from_dict"}


def _name_community(graph: GraphStore, member_qnames: list[str]) -> str:
    """Name a community from its dominant directory + top function name.

    'cluster_7' → 'graph/resolver' or 'memory/learning'
    """
    from collections import Counter

    dirs = Counter()
    func_names = []
    for qn in member_qnames:
        node = graph.get_node(qn)
        if not node:
            continue
        # Count directory
        parts = Path(node.file_path).parts
        if len(parts) >= 2:
            dirs[parts[0] + "/" + Path(node.file_path).stem] += 1
        elif len(parts) == 1:
            dirs[Path(node.file_path).stem] += 1
        # Collect function names (skip common ones)
        if node.kind == "Function" and node.name not in SKIP_NAMES:
            func_names.append(node.name)

    if dirs:
        top_dir = dirs.most_common(1)[0][0]
    else:
        top_dir = "unknown"

    # Use directory path if it's descriptive enough
    # e.g., "locapb/graph/resolver" → "graph/resolver"
    # Remove common prefixes
    name = top_dir
    for prefix in ("locapb/", "src/", "lib/", "app/"):
        if name.startswith(prefix):
            name = name[len(prefix):]

    return name


# F4: CRG §4.6 — tuned edge weights for Leiden clustering
EDGE_WEIGHTS = {
    "CALLS": 1.0,
    "INHERITS": 0.8,
    "IMPLEMENTS": 0.7,
    "DEPENDS_ON": 0.6,
    "IMPORTS_FROM": 0.5,
    "TESTED_BY": 0.4,
    "CONTAINS": 0.3,
}

# F5: CRG §4.6 + graphify — recursive split threshold
MAX_COMMUNITY_SIZE = 50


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

        # Insert community row FIRST (before assigning community_id to nodes — FK constraint)
        graph.conn.execute(
            "INSERT OR REPLACE INTO communities (id, name, label, cohesion, size) VALUES (?, ?, ?, 0.0, 0)",
            (community_id, dir_name, f"{dir_name}/ ({len(files)} files)"),
        )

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
        num = _detect_communities_leiden(graph)
        # F5: Split oversized communities recursively
        try:
            _split_large_communities(graph)
        except Exception:
            logger.debug("Could not split large communities", exc_info=True)
        return num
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

    # F4: Use ALL edge types with CRG §4.6 weights (not just CALLS/IMPORTS)
    edges = []
    weights = []
    edge_rows = graph.conn.execute(
        "SELECT source_qualified, target_qualified, kind FROM edges"
    ).fetchall()
    for r in edge_rows:
        src = name_to_idx.get(r["source_qualified"])
        tgt = name_to_idx.get(r["target_qualified"])
        if src is not None and tgt is not None:
            edges.append((src, tgt))
            weights.append(EDGE_WEIGHTS.get(r["kind"], 0.5))

    if not edges:
        return detect_communities_file_based(graph)

    g = ig.Graph(n=len(node_names), edges=edges, directed=True)
    g.es["weight"] = weights
    membership = g.community_leiden(objective_function="modularity", weights="weight")

    # Create community records FIRST (FK constraint)
    num_communities = max(membership.membership) + 1 if membership.membership else 0
    for cid in range(num_communities):
        graph.conn.execute(
            "INSERT OR REPLACE INTO communities (id, name, label, cohesion, size) VALUES (?, ?, ?, 0.0, 0)",
            (cid + 1, f"cluster_{cid}", f"Leiden cluster {cid}"),
        )

    # Assign communities to nodes
    for i, comm_id in enumerate(membership.membership):
        graph.conn.execute(
            "UPDATE nodes SET community_id = ? WHERE qualified_name = ?",
            (comm_id + 1, node_names[i]),
        )

    # Update community stats with meaningful names
    for cid in range(num_communities):
        members = [node_names[i] for i, c in enumerate(membership.membership) if c == cid]
        comm_name = _name_community(graph, members)
        graph.upsert_community(
            community_id=cid + 1,
            name=comm_name,
            label=f"{comm_name} ({len(members)} nodes)",
            cohesion=membership.modularity if hasattr(membership, 'modularity') else 0.0,
        )

    graph.conn.commit()
    return num_communities


def _split_large_communities(graph: GraphStore) -> None:
    """F5: Recursively split communities >50 nodes with a second Leiden pass.

    Both CRG §4.6 and graphify agree: communities >50 nodes should be
    split recursively to prevent one giant community from dominating.
    """
    import igraph as ig

    large = graph.conn.execute(
        "SELECT community_id, COUNT(*) as cnt FROM nodes "
        "WHERE community_id IS NOT NULL GROUP BY community_id HAVING cnt > ?",
        (MAX_COMMUNITY_SIZE,),
    ).fetchall()

    if not large:
        return

    # Find next available community ID
    max_id_row = graph.conn.execute(
        "SELECT COALESCE(MAX(id), 0) as max_id FROM communities"
    ).fetchone()
    next_id = max_id_row["max_id"] + 1

    for row in large:
        cid = row["community_id"]
        members = graph.conn.execute(
            "SELECT qualified_name FROM nodes WHERE community_id = ?", (cid,)
        ).fetchall()
        member_names = [m["qualified_name"] for m in members]
        sub_idx = {name: i for i, name in enumerate(member_names)}

        # Build subgraph edges with weights
        sub_edges = []
        sub_weights = []
        for name in member_names:
            edge_rows = graph.conn.execute(
                "SELECT target_qualified, kind FROM edges WHERE source_qualified = ?",
                (name,),
            ).fetchall()
            for e in edge_rows:
                if e["target_qualified"] in sub_idx:
                    sub_edges.append((sub_idx[name], sub_idx[e["target_qualified"]]))
                    sub_weights.append(EDGE_WEIGHTS.get(e["kind"], 0.5))

        if len(sub_edges) < 2:
            continue

        sg = ig.Graph(n=len(member_names), edges=sub_edges, directed=True)
        sg.es["weight"] = sub_weights
        sub_membership = sg.community_leiden(
            objective_function="modularity", weights="weight"
        )

        # Only split if Leiden found >1 sub-community
        sub_count = max(sub_membership.membership) + 1 if sub_membership.membership else 1
        if sub_count <= 1:
            continue

        # Reassign nodes to new sub-communities
        for i, sub_cid in enumerate(sub_membership.membership):
            new_cid = next_id + sub_cid
            graph.conn.execute(
                "UPDATE nodes SET community_id = ? WHERE qualified_name = ?",
                (new_cid, member_names[i]),
            )

        # Create new community records
        for sc in range(sub_count):
            sub_members = [
                member_names[i]
                for i, c in enumerate(sub_membership.membership)
                if c == sc
            ]
            graph.upsert_community(
                community_id=next_id + sc,
                name=f"cluster_{cid}_{sc}",
                label=f"Sub-cluster of {cid} ({len(sub_members)} nodes)",
                cohesion=0.0,
            )

        # Remove the now-empty parent community
        graph.conn.execute("DELETE FROM communities WHERE id = ?", (cid,))

        next_id += sub_count
        logger.info(
            "Split community %d (%d nodes) into %d sub-communities",
            cid, len(member_names), sub_count,
        )

    graph.conn.commit()
