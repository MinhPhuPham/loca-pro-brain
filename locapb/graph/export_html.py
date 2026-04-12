"""Generate interactive vis.js HTML visualization from locapb's graph.db.

Reads nodes/edges/communities directly from SQLite — no NetworkX needed.
Adapted from graphify's export.py pattern.
"""

from __future__ import annotations

import html as _html
import json
import logging
from pathlib import Path

from locapb.graph.store import GraphStore

logger = logging.getLogger(__name__)

COMMUNITY_COLORS = [
    "#4E79A7", "#F28E2B", "#E15759", "#76B7B2", "#59A14F",
    "#EDC948", "#B07AA1", "#FF9DA7", "#9C755F", "#BAB0AC",
    "#6366f1", "#ec4899", "#14b8a6", "#f97316", "#8b5cf6",
]

MAX_NODES = 5000
KIND_SHAPES = {
    "File": "square",
    "Class": "diamond",
    "Function": "dot",
    "Test": "triangle",
    "Type": "star",
}


def export_graph_html(graph: GraphStore, output_path: Path, title: str = "locapb") -> Path:
    """Generate interactive HTML graph visualization from graph.db.

    Features:
    - vis.js force-directed layout (ForceAtlas2)
    - Node size by degree, shape by kind, color by community
    - Click to inspect: callers, callees, risk, tests
    - Search box with live results
    - Community legend with toggle filter
    - Confidence-styled edges (solid=EXTRACTED, dashed=INFERRED/AMBIGUOUS)
    """
    # Read data from SQLite
    nodes_data = graph.conn.execute("""
        SELECT n.qualified_name, n.name, n.kind, n.file_path, n.line_start,
               n.community_id, n.risk_score, n.confidence
        FROM nodes n
        WHERE n.kind != 'File'
        LIMIT ?
    """, (MAX_NODES,)).fetchall()

    if not nodes_data:
        logger.warning("No nodes to visualize")
        return output_path

    edges_data = graph.conn.execute("""
        SELECT source_qualified, target_qualified, kind, weight, confidence
        FROM edges
        WHERE kind != 'CONTAINS'
          AND source_qualified IN (SELECT qualified_name FROM nodes WHERE kind != 'File')
          AND target_qualified IN (SELECT qualified_name FROM nodes WHERE kind != 'File')
    """).fetchall()

    communities = graph.get_all_communities()

    # Compute degrees
    degree: dict[str, int] = {}
    for e in edges_data:
        degree[e["source_qualified"]] = degree.get(e["source_qualified"], 0) + 1
        degree[e["target_qualified"]] = degree.get(e["target_qualified"], 0) + 1
    max_deg = max(degree.values()) if degree else 1

    # Build vis.js nodes
    node_set = set()
    vis_nodes = []
    for n in nodes_data:
        qn = n["qualified_name"]
        node_set.add(qn)
        cid = n["community_id"] or 0
        color = COMMUNITY_COLORS[cid % len(COMMUNITY_COLORS)]
        deg = degree.get(qn, 1)
        size = 8 + 25 * (deg / max_deg)
        font_size = 12 if deg >= max_deg * 0.1 else 0
        kind = n["kind"]

        vis_nodes.append({
            "id": qn,
            "label": _html.escape(n["name"]),
            "color": {"background": color, "border": color,
                      "highlight": {"background": "#ffffff", "border": color}},
            "size": round(size, 1),
            "shape": KIND_SHAPES.get(kind, "dot"),
            "font": {"size": font_size, "color": "#ffffff"},
            "community": cid,
            "community_name": "",
            "kind": kind,
            "file": _html.escape(n["file_path"] or ""),
            "line": n["line_start"] or 0,
            "risk": round(n["risk_score"] or 0, 2),
            "confidence": n["confidence"] or "EXTRACTED",
            "degree": deg,
        })

    # Set community names
    comm_names = {c.id: c.name or f"cluster_{c.id}" for c in communities}
    for vn in vis_nodes:
        vn["community_name"] = _html.escape(comm_names.get(vn["community"], "unknown"))

    # Build vis.js edges
    vis_edges = []
    for e in edges_data:
        if e["source_qualified"] not in node_set or e["target_qualified"] not in node_set:
            continue
        conf = e["confidence"] or "EXTRACTED"
        vis_edges.append({
            "from": e["source_qualified"],
            "to": e["target_qualified"],
            "kind": e["kind"],
            "title": f"{e['kind']} [{conf}]",
            "dashes": conf != "EXTRACTED",
            "width": 2 if conf == "EXTRACTED" else 1,
            "color": {"opacity": 0.7 if conf == "EXTRACTED" else 0.3},
            "confidence": conf,
        })

    # Build legend
    legend_data = []
    for c in sorted(communities, key=lambda x: -x.size):
        color = COMMUNITY_COLORS[c.id % len(COMMUNITY_COLORS)]
        legend_data.append({
            "cid": c.id,
            "color": color,
            "label": _html.escape(c.name or f"cluster_{c.id}"),
            "count": c.size,
        })

    stats_text = f"{len(vis_nodes)} nodes &middot; {len(vis_edges)} edges &middot; {len(communities)} communities"

    html_content = _build_html(
        title=_html.escape(title),
        nodes_json=json.dumps(vis_nodes),
        edges_json=json.dumps(vis_edges),
        legend_json=json.dumps(legend_data),
        stats=stats_text,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_content)
    logger.info("Graph HTML exported: %s (%d nodes, %d edges)", output_path, len(vis_nodes), len(vis_edges))
    return output_path


def _build_html(title: str, nodes_json: str, edges_json: str, legend_json: str, stats: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>locapb graph — {title}</title>
<script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ background: #0f0f1a; color: #e0e0e0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; display: flex; height: 100vh; overflow: hidden; }}
#graph {{ flex: 1; }}
#sidebar {{ width: 300px; background: #1a1a2e; border-left: 1px solid #2a2a4e; display: flex; flex-direction: column; overflow: hidden; }}
#search-wrap {{ padding: 12px; border-bottom: 1px solid #2a2a4e; }}
#search {{ width: 100%; background: #0f0f1a; border: 1px solid #3a3a5e; color: #e0e0e0; padding: 7px 10px; border-radius: 6px; font-size: 13px; outline: none; }}
#search:focus {{ border-color: #4E79A7; }}
#search-results {{ max-height: 160px; overflow-y: auto; padding: 4px 12px; border-bottom: 1px solid #2a2a4e; display: none; }}
.search-item {{ padding: 4px 6px; cursor: pointer; border-radius: 4px; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.search-item:hover {{ background: #2a2a4e; }}
#info-panel {{ padding: 14px; border-bottom: 1px solid #2a2a4e; min-height: 180px; overflow-y: auto; max-height: 300px; }}
#info-panel h3 {{ font-size: 13px; color: #aaa; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em; }}
#info-content {{ font-size: 13px; color: #ccc; line-height: 1.6; }}
#info-content .field {{ margin-bottom: 4px; }}
#info-content .field b {{ color: #e0e0e0; }}
#info-content .empty {{ color: #555; font-style: italic; }}
.neighbor-link {{ display: block; padding: 2px 6px; margin: 1px 0; border-radius: 3px; cursor: pointer; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-left: 3px solid #333; }}
.neighbor-link:hover {{ background: #2a2a4e; }}
#neighbors-list {{ max-height: 120px; overflow-y: auto; margin-top: 4px; }}
.risk-badge {{ padding: 1px 6px; border-radius: 3px; font-size: 11px; font-weight: bold; }}
.risk-high {{ background: #ef4444; color: white; }}
.risk-med {{ background: #f59e0b; color: black; }}
.risk-low {{ background: #22c55e; color: black; }}
#legend-wrap {{ flex: 1; overflow-y: auto; padding: 12px; }}
#legend-wrap h3 {{ font-size: 13px; color: #aaa; margin-bottom: 10px; text-transform: uppercase; letter-spacing: 0.05em; }}
.legend-item {{ display: flex; align-items: center; gap: 8px; padding: 4px 0; cursor: pointer; border-radius: 4px; font-size: 12px; }}
.legend-item:hover {{ background: #2a2a4e; padding-left: 4px; }}
.legend-item.dimmed {{ opacity: 0.35; }}
.legend-dot {{ width: 12px; height: 12px; border-radius: 50%; flex-shrink: 0; }}
.legend-label {{ flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.legend-count {{ color: #666; font-size: 11px; }}
#stats {{ padding: 10px 14px; border-top: 1px solid #2a2a4e; font-size: 11px; color: #555; }}
</style>
</head>
<body>
<div id="graph"></div>
<div id="sidebar">
  <div id="search-wrap">
    <input id="search" type="text" placeholder="Search functions, classes..." autocomplete="off">
    <div id="search-results"></div>
  </div>
  <div id="info-panel">
    <h3>Node Info</h3>
    <div id="info-content"><span class="empty">Click a node to inspect</span></div>
  </div>
  <div id="legend-wrap">
    <h3>Communities</h3>
    <div id="legend"></div>
  </div>
  <div id="stats">{stats}</div>
</div>

<script>
const RAW_NODES = {nodes_json};
const RAW_EDGES = {edges_json};
const LEGEND = {legend_json};

const nodesDS = new vis.DataSet(RAW_NODES.map(n => ({{
  id: n.id, label: n.label, color: n.color, size: n.size, shape: n.shape,
  font: n.font, title: n.label,
  _community: n.community, _community_name: n.community_name,
  _kind: n.kind, _file: n.file, _line: n.line, _risk: n.risk,
  _confidence: n.confidence, _degree: n.degree,
}})));

const edgesDS = new vis.DataSet(RAW_EDGES.map((e, i) => ({{
  id: i, from: e.from, to: e.to, title: e.title,
  dashes: e.dashes, width: e.width, color: e.color,
  arrows: {{ to: {{ enabled: true, scaleFactor: 0.4 }} }},
}})));

const container = document.getElementById('graph');
const network = new vis.Network(container, {{ nodes: nodesDS, edges: edgesDS }}, {{
  physics: {{
    enabled: true,
    solver: 'forceAtlas2Based',
    forceAtlas2Based: {{
      gravitationalConstant: -50,
      centralGravity: 0.005,
      springLength: 100,
      springConstant: 0.08,
      damping: 0.4,
      avoidOverlap: 0.8,
    }},
    stabilization: {{ iterations: 200, fit: true }},
  }},
  interaction: {{ hover: true, tooltipDelay: 100, hideEdgesOnDrag: true }},
  nodes: {{ borderWidth: 1.5 }},
  edges: {{ smooth: {{ type: 'continuous', roundness: 0.2 }}, selectionWidth: 3 }},
}});

network.once('stabilizationIterationsDone', () => {{
  network.setOptions({{ physics: {{ enabled: false }} }});
}});

function riskBadge(r) {{
  if (r > 0.5) return '<span class="risk-badge risk-high">'+r.toFixed(2)+'</span>';
  if (r > 0.2) return '<span class="risk-badge risk-med">'+r.toFixed(2)+'</span>';
  return '<span class="risk-badge risk-low">'+r.toFixed(2)+'</span>';
}}

function showInfo(nodeId) {{
  const n = nodesDS.get(nodeId);
  if (!n) return;
  const nbs = network.getConnectedNodes(nodeId);
  const nbItems = nbs.slice(0,15).map(nid => {{
    const nb = nodesDS.get(nid);
    const c = nb ? nb.color.background : '#555';
    return '<span class="neighbor-link" style="border-left-color:'+c+'" onclick="focusNode(\\''+nid+'\\')">'+((nb||{{}}).label||nid)+'</span>';
  }}).join('');
  document.getElementById('info-content').innerHTML =
    '<div class="field"><b>'+n.label+'</b> <small>('+n._kind+')</small></div>'+
    '<div class="field">File: '+n._file+':'+n._line+'</div>'+
    '<div class="field">Community: '+n._community_name+'</div>'+
    '<div class="field">Risk: '+riskBadge(n._risk)+'</div>'+
    '<div class="field">Confidence: '+n._confidence+'</div>'+
    '<div class="field">Degree: '+n._degree+'</div>'+
    (nbs.length ? '<div class="field" style="margin-top:6px;color:#aaa;font-size:11px">Connections ('+nbs.length+')</div><div id="neighbors-list">'+nbItems+'</div>' : '');
}}

function focusNode(nodeId) {{
  network.focus(nodeId, {{ scale: 1.4, animation: true }});
  network.selectNodes([nodeId]);
  showInfo(nodeId);
}}

let hoveredNodeId = null;
network.on('hoverNode', p => {{ hoveredNodeId = p.node; container.style.cursor = 'pointer'; }});
network.on('blurNode', () => {{ hoveredNodeId = null; container.style.cursor = 'default'; }});
container.addEventListener('click', () => {{ if (hoveredNodeId) {{ showInfo(hoveredNodeId); network.selectNodes([hoveredNodeId]); }} }});
network.on('click', p => {{ if (p.nodes.length) showInfo(p.nodes[0]); else if (!hoveredNodeId) document.getElementById('info-content').innerHTML = '<span class="empty">Click a node to inspect</span>'; }});

const searchInput = document.getElementById('search');
const searchResults = document.getElementById('search-results');
searchInput.addEventListener('input', () => {{
  const q = searchInput.value.toLowerCase().trim();
  searchResults.innerHTML = '';
  if (!q) {{ searchResults.style.display = 'none'; return; }}
  const matches = RAW_NODES.filter(n => n.label.toLowerCase().includes(q)).slice(0, 20);
  if (!matches.length) {{ searchResults.style.display = 'none'; return; }}
  searchResults.style.display = 'block';
  matches.forEach(n => {{
    const el = document.createElement('div');
    el.className = 'search-item';
    el.textContent = n.label + ' (' + n.kind + ')';
    el.style.borderLeft = '3px solid ' + n.color.background;
    el.style.paddingLeft = '8px';
    el.onclick = () => {{ focusNode(n.id); searchResults.style.display = 'none'; searchInput.value = ''; }};
    searchResults.appendChild(el);
  }});
}});

const hiddenCommunities = new Set();
const legendEl = document.getElementById('legend');
LEGEND.forEach(c => {{
  const item = document.createElement('div');
  item.className = 'legend-item';
  item.innerHTML = '<div class="legend-dot" style="background:'+c.color+'"></div><span class="legend-label">'+c.label+'</span><span class="legend-count">'+c.count+'</span>';
  item.onclick = () => {{
    if (hiddenCommunities.has(c.cid)) {{ hiddenCommunities.delete(c.cid); item.classList.remove('dimmed'); }}
    else {{ hiddenCommunities.add(c.cid); item.classList.add('dimmed'); }}
    nodesDS.update(RAW_NODES.filter(n => n.community === c.cid).map(n => ({{ id: n.id, hidden: hiddenCommunities.has(c.cid) }})));
  }};
  legendEl.appendChild(item);
}});
</script>
</body>
</html>"""
