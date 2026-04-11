#!/usr/bin/env bash
# =============================================================================
# locapb — Full Workflow Test
# Tests every feature of the system end-to-end with actual data.
# Usage: bash scripts/test_workflow.sh
# =============================================================================

set -e
PASS=0
FAIL=0
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

pass() { ((PASS++)); echo -e "  ${GREEN}✓${NC} $1"; }
fail() { ((FAIL++)); echo -e "  ${RED}✗${NC} $1: $2"; }

echo "============================================="
echo "  locapb Workflow Test"
echo "  $(date '+%Y-%m-%d %H:%M:%S')"
echo "============================================="
echo ""

# --- Clean workspace ---
WS_HASH=$(python3 -c "from locapb.core.workspace import workspace_hash; from pathlib import Path; print(workspace_hash(Path('$REPO_ROOT')))")
WS_DIR="$HOME/.locapb/workspaces/$WS_HASH"
rm -rf "$WS_DIR"

# =============================================================================
echo "1. CLI Commands"
# =============================================================================

# 1.1 Version
locapb --version >/dev/null 2>&1 && pass "locapb --version" || fail "version" "command failed"

# 1.2 Init
locapb init --stack "Python" --team "Test" 2>&1 | grep -q "Initialized" && pass "locapb init" || fail "init" "no output"

# 1.3 Build
BUILD_OUT=$(locapb build --force 2>&1)
echo "$BUILD_OUT" | grep -q "Build complete" && pass "locapb build" || fail "build" "no completion"
echo "$BUILD_OUT" | grep -q "Resolving cross-file calls" && pass "  resolver runs" || fail "resolver" "not in build"
echo "$BUILD_OUT" | grep -q "Communities:" && pass "  community detection" || fail "communities" "not in build"
echo "$BUILD_OUT" | grep -q "risk scores" && pass "  risk scoring" || fail "risk" "not in build"
echo "$BUILD_OUT" | grep -q "God nodes:" && pass "  god nodes" || fail "god_nodes" "not in build"
echo "$BUILD_OUT" | grep -q "GRAPH_REPORT.md" && pass "  GRAPH_REPORT generated" || fail "graph_report" "not in build"

# 1.4 Status
locapb status 2>&1 | grep -q "Code Graph:" && pass "locapb status" || fail "status" "no graph section"

# 1.5 Gain
locapb gain 2>&1 | grep -q "Token Savings" && pass "locapb gain" || fail "gain" "no dashboard"

# 1.6 Learn
LEARN_OUT=$(locapb learn --since HEAD 2>&1)
echo "$LEARN_OUT" | grep -q "Files changed:" && pass "locapb learn" || fail "learn" "no output"

# 1.7 Skills
locapb skills --help 2>&1 | grep -q "sync" && pass "locapb skills subcommands" || fail "skills" "no sync"

# 1.8 Hooks
locapb hooks --help 2>&1 | grep -q "install" && pass "locapb hooks subcommands" || fail "hooks" "no install"
locapb hooks show-config 2>&1 | grep -q "locapb_analyze" && pass "locapb hooks show-config" || fail "hooks config" "no tools"

echo ""

# =============================================================================
echo "2. Graph Engine"
# =============================================================================

python3 -c "
from pathlib import Path
from locapb.graph.store import GraphStore

g = GraphStore(Path('$WS_DIR') / 'graph.db')
stats = g.get_stats()

# Node count
assert stats['total_nodes'] > 100, f'Expected >100 nodes, got {stats[\"total_nodes\"]}'
print('PASS nodes:', stats['total_nodes'])

# Edge count
assert stats['total_edges'] > 500, f'Expected >500 edges, got {stats[\"total_edges\"]}'
print('PASS edges:', stats['total_edges'])

# FTS search
results = g.search_nodes('analyze')
assert len(results) > 0, 'FTS returned no results for analyze'
print('PASS fts_search:', len(results), 'results')

# BFS blast radius
impact = g.get_impact_radius(['locapb/brain/router.py::BrainRouter::analyze'], depth=2)
assert impact.total_count > 5, f'BFS too small: {impact.total_count}'
print('PASS bfs_impact:', impact.total_count, 'nodes')

# Resolver (should have EXTRACTED + INFERRED edges)
resolved = g.conn.execute(\"SELECT COUNT(*) FROM edges WHERE confidence = 'EXTRACTED' AND kind='CALLS'\").fetchone()[0]
inferred = g.conn.execute(\"SELECT COUNT(*) FROM edges WHERE confidence = 'INFERRED'\").fetchone()[0]
assert resolved > 0, 'No resolved calls'
print('PASS resolver: resolved=%d inferred=%d' % (resolved, inferred))

# Communities
assert stats['total_communities'] > 5, f'Expected >5 communities, got {stats[\"total_communities\"]}'
print('PASS communities:', stats['total_communities'])

# Risk scores
high_risk = g.conn.execute('SELECT COUNT(*) FROM nodes WHERE risk_score > 0.3').fetchone()[0]
assert high_risk > 0, 'No high-risk nodes'
print('PASS risk_scoring:', high_risk, 'high-risk nodes')

# God nodes
from locapb.graph.god_nodes import get_god_nodes
gods = get_god_nodes(g, top_n=5)
assert len(gods) > 0, 'No god nodes'
print('PASS god_nodes:', [gn['name'] for gn in gods])

# Edge weights differentiated
avg_weight = g.conn.execute('SELECT AVG(weight) FROM edges').fetchone()[0]
assert avg_weight < 0.95, f'Edge weights not differentiated: avg={avg_weight}'
print('PASS edge_weights: avg=%.2f' % avg_weight)

g.close()
" 2>&1 | while IFS= read -r line; do
    if [[ "$line" == PASS* ]]; then pass "${line#PASS }"; else echo "    $line"; fi
done

echo ""

# =============================================================================
echo "3. Memory Engine"
# =============================================================================

python3 -c "
import tempfile, shutil
from pathlib import Path
from locapb.memory.store import MemoryStore
from locapb.memory.hierarchy import infer_room, importance_recency_score, compute_freshness

tmp = tempfile.mkdtemp()
m = MemoryStore(Path(tmp) / 'memory.db')

# Documents CRUD
doc_id = m.store_document('auth uses JWT tokens', 'workspace', 'auth', 'facts', importance=0.8)
docs = m.get_documents(wing='workspace', room='auth')
assert len(docs) == 1, f'Expected 1 doc, got {len(docs)}'
print('PASS documents_crud: stored and retrieved')

# FTS on documents
searched = m.search_documents('JWT', wing='workspace')
assert len(searched) > 0, 'Document FTS failed'
print('PASS documents_fts: found', len(searched))

# Decisions with importance
dec_id = m.store_decision('auth', 'Use JWT for sessions', 'architecture', importance=0.9)
decs = m.get_active_decisions()
assert decs[0].importance == 0.9, f'Expected importance 0.9, got {decs[0].importance}'
print('PASS decisions_importance: %.1f' % decs[0].importance)

# Temporal facts
m.store_fact('auth', 'uses', 'cookies')
m.store_fact_with_invalidation('auth', 'uses', 'JWT')
current = m.query_facts_as_of('auth')
assert len(current) == 1 and current[0].object == 'JWT', 'Temporal fact failed'
timeline = m.get_fact_timeline('auth')
assert len(timeline) == 2, 'Timeline should have 2 entries'
print('PASS temporal_facts: current=%s timeline=%d' % (current[0].object, len(timeline)))

# Wiki pages
m.upsert_wiki_page('auth-guide', 'concepts', 'Auth Guide', 'JWT token auth...')
page = m.get_wiki_page('auth-guide')
assert page['freshness'] == 'green', f'Expected green, got {page[\"freshness\"]}'
print('PASS wiki_pages: freshness=%s' % page['freshness'])

# Hierarchy
assert infer_room('fix payment processing') == 'payments'
assert infer_room('add OAuth login') == 'auth'
assert infer_room('migrate database') == 'database'
print('PASS room_inference: payments/auth/database')

# Importance scoring
score = importance_recency_score(0.9, '2026-04-10T12:00:00Z')
assert score > 0.5, f'Score too low: {score}'
print('PASS importance_scoring: %.3f' % score)

# Freshness
assert compute_freshness(None) == 'green'
assert compute_freshness('2026-01-01T00:00:00Z') == 'red'
print('PASS freshness_badges: green/red')

# Patterns with wing/room
m.store_pattern('bug_fix', 'check null first', wing='workspace', room='payments')
patterns = m.get_patterns(task_type='bug_fix')
assert patterns[0].wing == 'workspace', f'Expected workspace, got {patterns[0].wing}'
print('PASS patterns_wing_room: wing=%s room=%s' % (patterns[0].wing, patterns[0].room))

m.close()
shutil.rmtree(tmp)
" 2>&1 | while IFS= read -r line; do
    if [[ "$line" == PASS* ]]; then pass "${line#PASS }"; else echo "    $line"; fi
done

echo ""

# =============================================================================
echo "4. Brain Router"
# =============================================================================

python3 -c "
from pathlib import Path
from locapb.core.workspace import Workspace
from locapb.core.config import DEFAULT_GLOBAL_DIR, load_config
from locapb.graph.store import GraphStore
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import create_vector_backend
from locapb.memory.layers import MemoryStack, MEMORY_PROTOCOL
from locapb.brain.router import BrainRouter

ws = Workspace(Path('$REPO_ROOT'), DEFAULT_GLOBAL_DIR)
config = load_config(workspace_path=ws.repo_path)
graph = GraphStore(ws.graph_db_path)
memory = MemoryStore(ws.memory_db_path)
vectors = create_vector_backend(ws.workspace_dir)
stack = MemoryStack(memory, vectors, ws.workspace_dir)
brain = BrainRouter(graph, memory, vectors, stack, ws.skills_dir, config)

# Analyze
result = brain.analyze('fix null check in processPayment')
d = result.to_dict()
assert d['intent']['task_type'] == 'bug_fix', f'Expected bug_fix, got {d[\"intent\"][\"task_type\"]}'
assert d['tokens_used'] > 100, f'Tokens too low: {d[\"tokens_used\"]}'
assert 'suggested_workflow' in d, 'Missing suggested_workflow'
print('PASS analyze: type=%s tokens=%d workflow=%s' % (d['intent']['task_type'], d['tokens_used'], 'yes' if d.get('suggested_workflow') else 'no'))

# Memory protocol in L0
l0 = stack.get_l0()
assert 'Memory Protocol' in l0, 'L0 missing protocol'
print('PASS memory_protocol: present in L0')

# Suggest
s = brain.suggest('add refund support')
assert s['task_type'] == 'feature', f'Expected feature, got {s[\"task_type\"]}'
assert 'suggested_workflow' in s, 'Missing workflow in suggest'
print('PASS suggest: type=%s workflow=yes' % s['task_type'])

# Auto-extraction (decisions should accumulate)
stats = memory.get_stats()
assert stats['total_prompts'] > 0, 'No prompts logged'
print('PASS auto_extraction: prompts=%d decisions=%d' % (stats['total_prompts'], stats['total_decisions']))

graph.close()
memory.close()
" 2>&1 | while IFS= read -r line; do
    if [[ "$line" == PASS* ]]; then pass "${line#PASS }"; else echo "    $line"; fi
done

echo ""

# =============================================================================
echo "5. Skill Files"
# =============================================================================

SKILLS_DIR="$WS_DIR/skills"
[ -f "$SKILLS_DIR/ARCHITECTURE.md" ] && pass "ARCHITECTURE.md exists" || fail "ARCHITECTURE.md" "missing"
[ -f "$SKILLS_DIR/CONVENTIONS.md" ] && pass "CONVENTIONS.md exists" || fail "CONVENTIONS.md" "missing"
[ -f "$SKILLS_DIR/GRAPH_REPORT.md" ] && pass "GRAPH_REPORT.md exists" || fail "GRAPH_REPORT.md" "missing"
[ -f "$SKILLS_DIR/RISK-ZONES.md" ] && pass "RISK-ZONES.md exists" || fail "RISK-ZONES.md" "missing"
[ -f "$SKILLS_DIR/DEPENDENCY-MAP.md" ] && pass "DEPENDENCY-MAP.md exists" || fail "DEPENDENCY-MAP.md" "missing"
[ -f "$SKILLS_DIR/TEST-MAP.md" ] && pass "TEST-MAP.md exists" || fail "TEST-MAP.md" "missing"
MODULES=$(ls "$SKILLS_DIR/modules/"*.md 2>/dev/null | wc -l)
[ "$MODULES" -gt 3 ] && pass "module docs: $MODULES files" || fail "module docs" "only $MODULES"

echo ""

# =============================================================================
echo "6. Session Learning Loop"
# =============================================================================

python3 -c "
from pathlib import Path
from locapb.core.workspace import Workspace
from locapb.core.config import DEFAULT_GLOBAL_DIR, load_config
from locapb.graph.store import GraphStore
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import create_vector_backend
from locapb.memory.learning import learn_from_changes

ws = Workspace(Path('$REPO_ROOT'), DEFAULT_GLOBAL_DIR)
config = load_config(workspace_path=ws.repo_path)
graph = GraphStore(ws.graph_db_path)
memory = MemoryStore(ws.memory_db_path)
vectors = create_vector_backend(ws.workspace_dir)

stats = learn_from_changes(
    repo_path=ws.repo_path, graph=graph, memory=memory,
    vectors=vectors, since='HEAD',
)

assert stats['files_changed'] > 0, 'No files detected'
print('PASS learn_files: %d changed' % stats['files_changed'])

assert stats['functions_changed'] > 0, 'No functions mapped'
print('PASS learn_functions: %d changed, %d affected' % (stats['functions_changed'], stats['functions_affected']))

assert stats['documents_stored'] > 0, 'No session document stored'
print('PASS learn_document: stored=%d' % stats['documents_stored'])

# Verify facts are capped (not N×M explosion)
assert stats['facts_stored'] < 50, f'Facts not capped: {stats[\"facts_stored\"]}'
print('PASS learn_fact_cap: %d facts (capped)' % stats['facts_stored'])

graph.close()
memory.close()
" 2>&1 | while IFS= read -r line; do
    if [[ "$line" == PASS* ]]; then pass "${line#PASS }"; else echo "    $line"; fi
done

echo ""

# =============================================================================
echo "============================================="
echo -e "  Results: ${GREEN}${PASS} passed${NC}, ${RED}${FAIL} failed${NC}"
echo "============================================="

[ "$FAIL" -eq 0 ] && exit 0 || exit 1
