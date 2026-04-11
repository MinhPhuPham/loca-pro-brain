#!/usr/bin/env bash
# =============================================================================
# locapb — Performance Benchmark
# Measures actual timing for every critical path.
# Usage: bash scripts/benchmark.sh
# =============================================================================

set -e
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

echo "============================================="
echo "  locapb Performance Benchmark"
echo "  $(date '+%Y-%m-%d %H:%M:%S')"
echo "  Repo: $REPO_ROOT"
echo "============================================="
echo ""

# Clean workspace
WS_HASH=$(python3 -c "from locapb.core.workspace import workspace_hash; from pathlib import Path; print(workspace_hash(Path('$REPO_ROOT')))")
WS_DIR="$HOME/.locapb/workspaces/$WS_HASH"
rm -rf "$WS_DIR"
locapb init --stack "Python" >/dev/null 2>&1

python3 -c "
import time
import json
from pathlib import Path
from locapb.core.workspace import Workspace
from locapb.core.config import DEFAULT_GLOBAL_DIR, load_config
from locapb.graph.store import GraphStore
from locapb.graph.incremental import full_build
from locapb.graph.resolver import resolve_calls
from locapb.graph.communities import detect_communities
from locapb.graph.risk import update_risk_scores
from locapb.graph.flows import detect_and_store_flows
from locapb.graph.god_nodes import get_god_nodes
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import create_vector_backend
from locapb.memory.layers import MemoryStack
from locapb.memory.learning import learn_from_changes
from locapb.brain.router import BrainRouter
from locapb.skills.generator import SkillGenerator
from locapb.skills.report import generate_graph_report

REPO = Path('$REPO_ROOT')
ws = Workspace(REPO, DEFAULT_GLOBAL_DIR)
config = load_config(workspace_path=REPO)

results = {}

def bench(name, fn):
    t0 = time.perf_counter()
    result = fn()
    elapsed = time.perf_counter() - t0
    results[name] = elapsed
    return result, elapsed

# ============================================
print('--- BUILD PIPELINE ---')
# ============================================

graph = GraphStore(ws.graph_db_path)

_, t = bench('full_build', lambda: full_build(REPO, graph, config, force=True))
stats = graph.get_stats()
print(f'  full_build:        {t:.3f}s  ({stats[\"total_nodes\"]} nodes, {stats[\"total_edges\"]} edges)')

_, t = bench('resolver', lambda: resolve_calls(graph))
print(f'  resolve_calls:     {t:.3f}s')

_, t = bench('communities', lambda: detect_communities(graph))
print(f'  communities:       {t:.3f}s  ({graph.count_communities()} clusters)')

_, t = bench('risk_scoring', lambda: update_risk_scores(graph))
print(f'  risk_scoring:      {t:.3f}s')

_, t = bench('flow_detection', lambda: detect_and_store_flows(graph))
print(f'  flow_detection:    {t:.3f}s')

_, t = bench('god_nodes', lambda: get_god_nodes(graph, top_n=10))
print(f'  god_nodes:         {t:.3f}s')

memory = MemoryStore(ws.memory_db_path)
gen = SkillGenerator(graph, memory, ws.skills_dir)
_, t = bench('skill_generation', lambda: gen.generate_all())
print(f'  skill_generation:  {t:.3f}s')

_, t = bench('graph_report', lambda: generate_graph_report(graph, ws.skills_dir))
print(f'  graph_report:      {t:.3f}s')

total_build = sum(results[k] for k in ['full_build', 'resolver', 'communities', 'risk_scoring', 'flow_detection', 'god_nodes', 'skill_generation', 'graph_report'])
print(f'  TOTAL BUILD:       {total_build:.3f}s')
print()

# ============================================
print('--- QUERY PERFORMANCE ---')
# ============================================

# BFS
_, t = bench('bfs_depth2', lambda: graph.get_impact_radius(
    ['locapb/brain/router.py::BrainRouter::analyze'], depth=2, limit=200))
print(f'  bfs_depth2:        {t*1000:.1f}ms')

# BFS minimal
_, t = bench('bfs_minimal', lambda: graph.get_impact_radius(
    ['locapb/brain/router.py::BrainRouter::analyze'], depth=2, limit=200, detail_level='minimal'))
print(f'  bfs_minimal:       {t*1000:.1f}ms')

# FTS search
_, t = bench('fts_search', lambda: graph.search_nodes('analyze'))
print(f'  fts_search:        {t*1000:.1f}ms')

# Stats query
_, t = bench('graph_stats', lambda: graph.get_stats())
print(f'  graph_stats:       {t*1000:.1f}ms')

print()

# ============================================
print('--- MEMORY PERFORMANCE ---')
# ============================================

vectors = create_vector_backend(ws.workspace_dir)
stack = MemoryStack(memory, vectors, ws.workspace_dir)

# Store 100 decisions
t0 = time.perf_counter()
for i in range(100):
    memory.store_decision(f'topic_{i}', f'Decision {i}: use pattern {i}', importance=0.5 + (i%5)*0.1)
t_bulk_dec = time.perf_counter() - t0
print(f'  100 decisions:     {t_bulk_dec*1000:.1f}ms  ({t_bulk_dec/100*1000:.2f}ms/each)')

# L0 retrieval
_, t = bench('l0_retrieval', lambda: stack.get_l0())
print(f'  L0 (identity):     {t*1000:.1f}ms')

# L1 retrieval (importance scoring)
_, t = bench('l1_retrieval', lambda: stack.get_l1())
print(f'  L1 (decisions):    {t*1000:.1f}ms')

# L2 retrieval
_, t = bench('l2_retrieval', lambda: stack.get_l2(keywords=['payment', 'auth'], task_type='bug_fix'))
print(f'  L2 (recall):       {t*1000:.1f}ms')

# Full gather
_, t = bench('memory_gather', lambda: stack.gather(keywords=['payment'], task_type='bug_fix'))
print(f'  Full gather:       {t*1000:.1f}ms')

# FTS search
_, t = bench('decision_fts', lambda: memory.search_decisions('pattern'))
print(f'  Decision FTS:      {t*1000:.1f}ms')

print()

# ============================================
print('--- ANALYZE PIPELINE (end-to-end) ---')
# ============================================

brain = BrainRouter(graph, memory, vectors, stack, ws.skills_dir, config)

# Cold analyze
_, t = bench('analyze_cold', lambda: brain.analyze('fix null check in processPayment'))
print(f'  analyze (cold):    {t*1000:.1f}ms')

# Warm analyze (second call, caches warm)
_, t = bench('analyze_warm', lambda: brain.analyze('add refund support'))
print(f'  analyze (warm):    {t*1000:.1f}ms')

# Suggest (lightweight)
_, t = bench('suggest', lambda: brain.suggest('how does auth work'))
print(f'  suggest:           {t*1000:.1f}ms')

# Verify token output
result = brain.analyze('fix bug in payments')
d = result.to_dict()
print(f'  payload tokens:    {d[\"tokens_used\"]}')
print(f'  skills loaded:     {d[\"skills_loaded\"]}')

print()

# ============================================
print('--- SESSION LEARNING ---')
# ============================================

_, t = bench('learn_session', lambda: learn_from_changes(
    repo_path=REPO, graph=graph, memory=memory, vectors=vectors, since='HEAD'))
print(f'  learn_from_changes: {t:.3f}s')

print()

# ============================================
print('--- INCREMENTAL UPDATE ---')
# ============================================

from locapb.graph.incremental import incremental_update
_, t = bench('incremental', lambda: incremental_update(REPO, graph, config))
print(f'  incremental_update: {t:.3f}s')

print()

# ============================================
print('--- DB SIZES ---')
# ============================================

g_size = ws.graph_db_path.stat().st_size / 1024
m_size = ws.memory_db_path.stat().st_size / 1024
skills_size = sum(f.stat().st_size for f in ws.skills_dir.rglob('*.md')) / 1024 if ws.skills_dir.exists() else 0
print(f'  graph.db:          {g_size:.0f} KB')
print(f'  memory.db:         {m_size:.0f} KB')
print(f'  skills/*.md:       {skills_size:.0f} KB')

print()

# ============================================
print('--- TARGETS vs ACTUAL ---')
# ============================================

targets = {
    'full_build': 15.0,
    'analyze_warm': 0.5,
    'bfs_depth2': 0.01,
    'fts_search': 0.01,
    'l1_retrieval': 0.01,
    'memory_gather': 0.05,
    'incremental': 3.0,
}

all_pass = True
for name, target_s in targets.items():
    actual = results.get(name, 0)
    if name in ('analyze_warm', 'bfs_depth2', 'fts_search', 'l1_retrieval', 'memory_gather'):
        actual_display = f'{actual*1000:.1f}ms'
        target_display = f'{target_s*1000:.0f}ms'
    else:
        actual_display = f'{actual:.3f}s'
        target_display = f'{target_s:.1f}s'

    status = '✓' if actual <= target_s else '✗'
    if actual > target_s:
        all_pass = False
    print(f'  {status} {name:20s} actual={actual_display:>10s}  target=<{target_display}')

print()
if all_pass:
    print('  ALL TARGETS MET')
else:
    print('  SOME TARGETS MISSED (see ✗ above)')

graph.close()
memory.close()
"
