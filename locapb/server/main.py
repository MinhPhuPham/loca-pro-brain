"""MCP server for locapb. Exposes code graph, memory, and analysis tools via stdio."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from locapb.brain.assembler import AnalysisResult
from locapb.brain.router import BrainRouter
from locapb.core.config import load_config
from locapb.core.providers import create_provider
from locapb.core.tokens import estimate_tokens
from locapb.core.workspace import Workspace
from locapb.graph.store import GraphStore
from locapb.memory.layers import MemoryStack
from locapb.memory.store import MemoryStore
from locapb.memory.vectors import create_vector_backend

logger = logging.getLogger(__name__)


class LocapbServer:
    """Main locapb MCP server. Registers all tools and handles requests."""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.config = load_config(
            global_dir=workspace.global_dir,
            workspace_path=workspace.repo_path,
        )
        self.graph = GraphStore(workspace.graph_db_path)
        self.memory = MemoryStore(workspace.memory_db_path)
        self.vectors = create_vector_backend(workspace.workspace_dir)
        self.memory_stack = MemoryStack(self.memory, self.vectors, workspace.workspace_dir, graph=self.graph)
        self.provider = create_provider(self.config.data)
        self.brain = BrainRouter(
            graph=self.graph,
            memory=self.memory,
            vectors=self.vectors,
            memory_stack=self.memory_stack,
            skills_dir=workspace.skills_dir,
            config=self.config,
        )
        self.server = Server("locapb")
        self._register_tools()

    def _register_tools(self) -> None:
        """Register all 30 MCP tools."""

        @self.server.list_tools()
        async def list_tools() -> list[Tool]:
            return [
                # --- PRIMARY (5) ---
                Tool(
                    name="locapb_analyze",
                    description="PRIMARY entry point. Analyze a task and return full context package (graph + memory + skills). Call this FIRST before reading files or writing code.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "task": {"type": "string", "description": "The task description"},
                            "files_hint": {"type": "array", "items": {"type": "string"}, "description": "Optional file paths for context"},
                        },
                        "required": ["task"],
                    },
                ),
                Tool(
                    name="locapb_plan",
                    description="Build execution plan for medium/big tasks. Returns step-by-step plan with files, functions, risk per step.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "task": {"type": "string"},
                            "size_override": {"type": "string", "enum": ["medium", "big"]},
                        },
                        "required": ["task"],
                    },
                ),
                Tool(
                    name="locapb_execute_step",
                    description="Get full context for one step of an active plan.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "plan_id": {"type": "string"},
                            "step_number": {"type": "integer"},
                        },
                        "required": ["plan_id", "step_number"],
                    },
                ),
                Tool(
                    name="locapb_status",
                    description="Workspace health: graph stats, memory stats, skills count.",
                    inputSchema={"type": "object", "properties": {}},
                ),
                Tool(
                    name="locapb_suggest",
                    description="Lightweight suggestion without full analysis. Quick task classification.",
                    inputSchema={"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]},
                ),
                # --- LEARNING (3) ---
                Tool(
                    name="locapb_feedback",
                    description="Report outcome of the last task. Triggers pattern reinforcement.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "outcome": {"type": "string", "enum": ["success", "partial", "failed"]},
                            "note": {"type": "string"},
                        },
                        "required": ["outcome"],
                    },
                ),
                Tool(
                    name="locapb_remember",
                    description="Store an important decision or fact in workspace memory.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "decision": {"type": "string"},
                            "category": {"type": "string", "enum": ["architecture", "convention", "tool", "process", "general"], "default": "general"},
                            "topic": {"type": "string"},
                        },
                        "required": ["decision"],
                    },
                ),
                Tool(
                    name="locapb_forget",
                    description="Mark a decision as superseded.",
                    inputSchema={"type": "object", "properties": {"decision_query": {"type": "string"}}, "required": ["decision_query"]},
                ),
                # --- GRAPH (9) ---
                Tool(name="locapb_graph_search", description="Search code graph for functions/classes by name.", inputSchema={
                    "type": "object", "properties": {"pattern": {"type": "string"}, "kind": {"type": "string"}, "limit": {"type": "integer", "default": 20}}, "required": ["pattern"]}),
                Tool(name="locapb_graph_impact", description="Get blast radius: callers, callees, tests for a target. Use detail_level='minimal' for compact output.", inputSchema={
                    "type": "object", "properties": {"target": {"type": "string"}, "depth": {"type": "integer", "default": 2}, "limit": {"type": "integer", "default": 50}, "detail_level": {"type": "string", "enum": ["standard", "minimal"], "default": "standard"}}, "required": ["target"]}),
                Tool(name="locapb_graph_risk", description="Get risk score for a node.", inputSchema={
                    "type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}),
                Tool(name="locapb_graph_flows", description="List execution flows sorted by criticality.", inputSchema={
                    "type": "object", "properties": {"top": {"type": "integer", "default": 10}}}),
                Tool(name="locapb_graph_flow_detail", description="Get full detail for an execution flow.", inputSchema={
                    "type": "object", "properties": {"flow_id": {"type": "integer"}}, "required": ["flow_id"]}),
                Tool(name="locapb_graph_community", description="Get community members and stats.", inputSchema={
                    "type": "object", "properties": {"community_id": {"type": "integer"}}, "required": ["community_id"]}),
                Tool(name="locapb_graph_tests", description="Get test coverage for a target.", inputSchema={
                    "type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}),
                Tool(name="locapb_graph_architecture", description="Get full architecture overview.", inputSchema={"type": "object", "properties": {}}),
                Tool(name="locapb_graph_diff", description="What changed since last commit.", inputSchema={
                    "type": "object", "properties": {"base": {"type": "string", "default": "HEAD~1"}}}),
                # --- MEMORY (6) ---
                Tool(name="locapb_memory_search", description="Deep search across all memory (L3).", inputSchema={
                    "type": "object", "properties": {"query": {"type": "string"}, "top_k": {"type": "integer", "default": 10}}, "required": ["query"]}),
                Tool(name="locapb_memory_decisions", description="List active decisions.", inputSchema={
                    "type": "object", "properties": {"category": {"type": "string"}, "status": {"type": "string", "default": "active"}}}),
                Tool(name="locapb_memory_facts", description="Query temporal facts.", inputSchema={
                    "type": "object", "properties": {"subject": {"type": "string"}}, "required": ["subject"]}),
                Tool(name="locapb_memory_history", description="Past prompts about a topic.", inputSchema={
                    "type": "object", "properties": {"target": {"type": "string"}, "limit": {"type": "integer", "default": 10}}, "required": ["target"]}),
                Tool(name="locapb_memory_patterns", description="Success patterns for a task type.", inputSchema={
                    "type": "object", "properties": {"task_type": {"type": "string"}, "min_effectiveness": {"type": "number", "default": 0.5}}}),
                Tool(name="locapb_memory_entities", description="List known entities (people, services, tools).", inputSchema={
                    "type": "object", "properties": {"kind": {"type": "string"}}}),
                # --- SKILLS (3) ---
                Tool(name="locapb_skill_read", description="Read a specific skill file.", inputSchema={
                    "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}),
                Tool(name="locapb_skill_list", description="List available skill files.", inputSchema={"type": "object", "properties": {}}),
                Tool(name="locapb_skill_search", description="Search across skill files.", inputSchema={
                    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}),
                # --- SKILLS CONTROL (4) ---
                Tool(name="locapb_uskill_list", description="List installed user skills (SwiftUI, Kotlin, Python, etc.).", inputSchema={
                    "type": "object", "properties": {"language": {"type": "string", "description": "Filter by language: swiftui, kotlin, python..."}}}),
                Tool(name="locapb_uskill_read", description="Read an installed user skill (SKILL.md or a reference file).", inputSchema={
                    "type": "object", "properties": {"name": {"type": "string"}, "ref": {"type": "string", "description": "Reference file name (without .md)"}}, "required": ["name"]}),
                Tool(name="locapb_uskill_refs", description="List available reference files for an installed skill.", inputSchema={
                    "type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}),
                Tool(name="locapb_uskill_search", description="Search installed user skills by keyword.", inputSchema={
                    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}),
                # --- WORKSPACE (4) ---
                Tool(name="locapb_build", description="Full graph + skills rebuild.", inputSchema={
                    "type": "object", "properties": {"force": {"type": "boolean", "default": False}}}),
                Tool(name="locapb_update", description="Incremental update: re-parse changed files.", inputSchema={"type": "object", "properties": {}}),
                Tool(name="locapb_snapshot", description="Save named context snapshot.", inputSchema={
                    "type": "object", "properties": {"label": {"type": "string"}}}),
                Tool(name="locapb_config", description="View or update config.", inputSchema={
                    "type": "object", "properties": {"key": {"type": "string"}, "value": {"type": "string"}}}),
            ]

        @self.server.call_tool()
        async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
            try:
                result = await self._dispatch_tool(name, arguments)
                return [TextContent(type="text", text=json.dumps(result, indent=2, default=str))]
            except Exception as e:
                logger.exception("Tool error: %s", name)
                return [TextContent(type="text", text=json.dumps({"error": str(e)}))]

    async def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict:
        handlers: dict[str, Any] = {
            # Primary
            "locapb_analyze": self._handle_analyze,
            "locapb_plan": self._handle_plan,
            "locapb_execute_step": self._handle_execute_step,
            "locapb_status": self._handle_status,
            "locapb_suggest": self._handle_suggest,
            # Learning
            "locapb_feedback": self._handle_feedback,
            "locapb_remember": self._handle_remember,
            "locapb_forget": self._handle_forget,
            # Graph
            "locapb_graph_search": self._handle_graph_search,
            "locapb_graph_impact": self._handle_graph_impact,
            "locapb_graph_risk": self._handle_graph_risk,
            "locapb_graph_flows": self._handle_graph_flows,
            "locapb_graph_flow_detail": self._handle_graph_flow_detail,
            "locapb_graph_community": self._handle_graph_community,
            "locapb_graph_tests": self._handle_graph_tests,
            "locapb_graph_architecture": self._handle_graph_architecture,
            "locapb_graph_diff": self._handle_graph_diff,
            # Memory
            "locapb_memory_search": self._handle_memory_search,
            "locapb_memory_decisions": self._handle_memory_decisions,
            "locapb_memory_facts": self._handle_memory_facts,
            "locapb_memory_history": self._handle_memory_history,
            "locapb_memory_patterns": self._handle_memory_patterns,
            "locapb_memory_entities": self._handle_memory_entities,
            # Skills
            "locapb_skill_read": self._handle_skill_read,
            "locapb_skill_list": self._handle_skill_list,
            "locapb_skill_search": self._handle_skill_search,
            # Skills Control
            "locapb_uskill_list": self._handle_uskill_list,
            "locapb_uskill_read": self._handle_uskill_read,
            "locapb_uskill_refs": self._handle_uskill_refs,
            "locapb_uskill_search": self._handle_uskill_search,
            # Workspace
            "locapb_build": self._handle_build,
            "locapb_update": self._handle_update,
            "locapb_snapshot": self._handle_snapshot,
            "locapb_config": self._handle_config,
        }
        handler = handlers.get(name)
        if not handler:
            return {"error": f"Unknown tool: {name}"}
        return await handler(args)

    # --- PRIMARY ---

    async def _handle_analyze(self, args: dict) -> dict:
        result = self.brain.analyze(args["task"], args.get("files_hint"))
        return result.to_dict()

    async def _handle_plan(self, args: dict) -> dict:
        from locapb.brain.intent import classify_intent
        intent = classify_intent(args["task"], None, self.graph)
        size = args.get("size_override") or "medium"

        # Build steps from graph analysis
        steps = []
        if intent.targets:
            impact = self.graph.get_impact_radius(intent.targets[:5], depth=2)
            files = list(set(n.file_path for n in impact.all_nodes))
            for i, f in enumerate(files[:12]):
                nodes_in_file = [n for n in impact.all_nodes if n.file_path == f]
                steps.append({
                    "step": i + 1,
                    "description": f"Modify {f}",
                    "files": [f],
                    "functions": [n.name for n in nodes_in_file[:5]],
                    "risk": max((n.risk_score for n in nodes_in_file), default=0.0),
                })
        else:
            steps.append({"step": 1, "description": args["task"], "files": [], "functions": [], "risk": 0.0})

        plan_id = self.memory.create_plan(
            title=args["task"][:100],
            steps=steps,
            task_type=intent.task_type,
            size=size,
        )
        return {"plan_id": plan_id, "title": args["task"][:100], "size": size, "steps": steps, "total_steps": len(steps)}

    async def _handle_execute_step(self, args: dict) -> dict:
        plan = self.memory.get_plan(args["plan_id"])
        if not plan:
            return {"error": "Plan not found"}
        step_num = args["step_number"]
        if step_num >= len(plan["steps"]):
            return {"error": "Step number out of range"}
        step = plan["steps"][step_num]

        # Get context for this step's files
        result = self.brain.analyze(step["description"], step.get("files"))
        self.memory.advance_plan_step(args["plan_id"])
        return {"step": step, "context": result.to_dict()}

    async def _handle_status(self, args: dict) -> dict:
        graph_stats = self.graph.get_stats()
        memory_stats = self.memory.get_stats()
        skills_count = sum(1 for _ in self.workspace.skills_dir.rglob("*.md")) if self.workspace.skills_dir.exists() else 0
        return {
            "workspace": {"name": self.workspace.name, "path": str(self.workspace.repo_path), "initialized": self.workspace.is_initialized()},
            "graph": graph_stats,
            "memory": memory_stats,
            "skills_count": skills_count,
        }

    async def _handle_suggest(self, args: dict) -> dict:
        return self.brain.suggest(args["task"])

    # --- LEARNING ---

    async def _handle_feedback(self, args: dict) -> dict:
        recent = self.memory.get_recent_prompts(limit=1)
        if recent:
            self.memory.update_prompt_outcome(recent[0].id, args["outcome"], args.get("note"))

            # Reinforce/weaken patterns based on outcome
            if recent[0].task_type:
                patterns = self.memory.get_patterns(task_type=recent[0].task_type)
                for p in patterns:
                    if args["outcome"] == "success":
                        new_eff = min(1.0, p.effectiveness + 0.1)
                    elif args["outcome"] == "failed":
                        new_eff = max(0.0, p.effectiveness - 0.15)
                    else:
                        continue
                    self.memory.update_pattern(p.id, effectiveness=new_eff, hit_count=p.hit_count + 1)
                    if new_eff < 0.2 and p.hit_count >= 5:
                        self.memory.archive_pattern(p.id)

        return {"recorded": True, "outcome": args["outcome"]}

    async def _handle_remember(self, args: dict) -> dict:
        topic = args.get("topic", args["decision"][:50])
        dec_id = self.memory.store_decision(topic=topic, decision=args["decision"], category=args.get("category", "general"))
        self.vectors.upsert(f"decision_{dec_id}", args["decision"], {"type": "decision", "topic": topic, "status": "active"})
        return {"stored": True, "id": dec_id, "topic": topic}

    async def _handle_forget(self, args: dict) -> dict:
        decisions = self.memory.search_decisions(args["decision_query"], limit=3)
        superseded = []
        for d in decisions:
            if d.status == "active":
                self.memory.supersede_decision(d.id)
                self.vectors.update_metadata(f"decision_{d.id}", {"status": "superseded"})
                superseded.append(d.id)
        return {"superseded": superseded, "count": len(superseded)}

    # --- GRAPH ---

    async def _handle_graph_search(self, args: dict) -> dict:
        nodes = self.graph.search_nodes(args["pattern"], kind=args.get("kind"), limit=args.get("limit", 20))
        return {"results": [{"qualified_name": n.qualified_name, "kind": n.kind, "name": n.name, "file": f"{n.file_path}:{n.line_start}", "risk": n.risk_score} for n in nodes], "count": len(nodes)}

    async def _handle_graph_impact(self, args: dict) -> dict:
        target = args["target"]
        node = self.graph.get_node(target)
        if not node:
            search = self.graph.search_nodes(target, limit=1)
            if search:
                target = search[0].qualified_name
            else:
                return {"error": f"Node not found: {target}"}
        impact = self.graph.get_impact_radius(
            [target], depth=args.get("depth", 2), limit=args.get("limit", 50),
            detail_level=args.get("detail_level", "standard"),
        )
        tests = self.graph.get_tests_for(target)
        return {
            "target": target,
            "callers": [{"name": n.name, "file": n.file_path, "risk": n.risk_score} for n in impact.backward],
            "callees": [{"name": n.name, "file": n.file_path} for n in impact.forward],
            "tests": [{"name": n.name, "file": n.file_path} for n in tests],
            "total_affected": impact.total_count,
            "test_coverage": "covered" if tests else "NO TEST COVERAGE",
        }

    async def _handle_graph_risk(self, args: dict) -> dict:
        node = self.graph.get_node(args["target"])
        if not node:
            search = self.graph.search_nodes(args["target"], limit=1)
            node = search[0] if search else None
        if not node:
            return {"error": "Node not found"}
        callers = self.graph.get_callers(node.qualified_name)
        tests = self.graph.get_tests_for(node.qualified_name)
        return {"target": node.qualified_name, "risk_score": node.risk_score, "callers": len(callers), "tests": len(tests), "kind": node.kind, "file": node.file_path}

    async def _handle_graph_flows(self, args: dict) -> dict:
        rows = self.graph.conn.execute("SELECT * FROM flows ORDER BY criticality DESC LIMIT ?", (args.get("top", 10),)).fetchall()
        return {"flows": [{"id": r["id"], "name": r["name"], "entry_point": r["entry_point"], "criticality": r["criticality"]} for r in rows]}

    async def _handle_graph_flow_detail(self, args: dict) -> dict:
        row = self.graph.conn.execute("SELECT * FROM flows WHERE id = ?", (args["flow_id"],)).fetchone()
        if not row:
            return {"error": "Flow not found"}
        import json as _json
        return {"id": row["id"], "name": row["name"], "entry_point": row["entry_point"], "criticality": row["criticality"], "nodes": _json.loads(row["node_chain"])}

    async def _handle_graph_community(self, args: dict) -> dict:
        community = self.graph.get_community(args["community_id"])
        if not community:
            return {"error": "Community not found"}
        members = self.graph.conn.execute("SELECT qualified_name, kind, name, file_path FROM nodes WHERE community_id = ? LIMIT 50", (args["community_id"],)).fetchall()
        return {"id": community.id, "name": community.name, "cohesion": community.cohesion, "size": community.size, "members": [{"name": m["name"], "kind": m["kind"], "file": m["file_path"]} for m in members]}

    async def _handle_graph_tests(self, args: dict) -> dict:
        target = args["target"]
        node = self.graph.get_node(target) or (self.graph.search_nodes(target, limit=1) or [None])[0]
        if not node:
            return {"error": "Node not found"}
        tests = self.graph.get_tests_for(node.qualified_name)
        return {"target": node.qualified_name, "tests": [{"name": t.name, "file": t.file_path, "line": t.line_start} for t in tests], "covered": len(tests) > 0}

    async def _handle_graph_architecture(self, args: dict) -> dict:
        stats = self.graph.get_stats()
        langs = self.graph.get_language_distribution()
        communities = self.graph.get_all_communities()
        return {"stats": stats, "languages": langs, "communities": [{"id": c.id, "name": c.name, "size": c.size, "cohesion": c.cohesion} for c in communities]}

    async def _handle_graph_diff(self, args: dict) -> dict:
        changed = self.workspace.get_changed_files(args.get("base", "HEAD~1"))
        affected_nodes = []
        for f in changed[:20]:
            nodes = self.graph.get_nodes_by_file(f)
            affected_nodes.extend([{"name": n.name, "kind": n.kind, "file": n.file_path} for n in nodes])
        return {"changed_files": changed, "affected_nodes": affected_nodes}

    # --- MEMORY ---

    async def _handle_memory_search(self, args: dict) -> dict:
        text = self.memory_stack.get_l3(args["query"])
        return {"results": text}

    async def _handle_memory_decisions(self, args: dict) -> dict:
        cat = args.get("category")
        decisions = self.memory.get_active_decisions(categories=[cat] if cat else None)
        return {"decisions": [{"id": d.id, "topic": d.topic, "category": d.category, "decision": d.decision, "timestamp": d.timestamp[:10]} for d in decisions]}

    async def _handle_memory_facts(self, args: dict) -> dict:
        facts = self.memory.get_current_facts(args["subject"])
        return {"facts": [{"subject": f.subject, "predicate": f.predicate, "object": f.object, "since": f.valid_from[:10]} for f in facts]}

    async def _handle_memory_history(self, args: dict) -> dict:
        prompts = self.memory.get_recent_prompts_about([args["target"]], limit=args.get("limit", 10))
        return {"history": [{"timestamp": p.timestamp[:10], "input": p.user_input[:100], "outcome": p.outcome} for p in prompts]}

    async def _handle_memory_patterns(self, args: dict) -> dict:
        patterns = self.memory.get_patterns(task_type=args.get("task_type"), min_effectiveness=args.get("min_effectiveness", 0.5))
        return {"patterns": [{"task_type": p.task_type, "pattern": p.pattern, "effectiveness": p.effectiveness, "hits": p.hit_count} for p in patterns]}

    async def _handle_memory_entities(self, args: dict) -> dict:
        entities = self.memory.get_entities(kind=args.get("kind"))
        return {"entities": [{"name": e.name, "kind": e.kind, "properties": e.properties, "last_seen": e.last_seen[:10]} for e in entities]}

    # --- SKILLS ---

    async def _handle_skill_read(self, args: dict) -> dict:
        path = self.workspace.skills_dir / args["path"]
        if not path.exists():
            return {"error": f"Skill file not found: {args['path']}"}
        return {"path": args["path"], "content": path.read_text(), "tokens": estimate_tokens(path.read_text())}

    async def _handle_skill_list(self, args: dict) -> dict:
        files = []
        if self.workspace.skills_dir.exists():
            for f in sorted(self.workspace.skills_dir.rglob("*.md")):
                rel = str(f.relative_to(self.workspace.skills_dir))
                content = f.read_text()
                files.append({"path": rel, "tokens": estimate_tokens(content)})
        return {"files": files, "count": len(files)}

    async def _handle_skill_search(self, args: dict) -> dict:
        """F8: Skill search with llm-wiki weighted scoring formula."""
        query = args["query"].lower()
        tokens = query.split()
        results = []
        if self.workspace.skills_dir.exists():
            for f in self.workspace.skills_dir.rglob("*.md"):
                content = f.read_text()
                content_lower = content.lower()
                title = f.stem.lower()

                # F8: llm-wiki scoring: +100 exact phrase in title, +50 exact in body,
                # +20 per token in title, +10 per token in body
                score = 0
                if query in title:
                    score += 100
                if query in content_lower:
                    score += 50
                for t in tokens:
                    if t in title:
                        score += 20
                    if t in content_lower:
                        score += 10

                if score > 0:
                    rel = str(f.relative_to(self.workspace.skills_dir))
                    matches = [line.strip() for line in content.split("\n") if query in line.lower()][:3]
                    results.append({"path": rel, "matches": matches, "score": score})

        # Sort by score descending (most relevant first)
        results.sort(key=lambda r: r["score"], reverse=True)
        return {"results": results[:20], "count": len(results)}

    # --- SKILLS CONTROL ---

    def _get_registry(self):
        from locapb.skills_control.registry import SkillsRegistry
        return SkillsRegistry(self.workspace.workspace_dir)

    async def _handle_uskill_list(self, args: dict) -> dict:
        registry = self._get_registry()
        skills = registry.list_skills(language=args.get("language"))
        return {"skills": [s.to_dict() for s in skills], "count": len(skills)}

    async def _handle_uskill_read(self, args: dict) -> dict:
        registry = self._get_registry()
        ref = args.get("ref")
        if ref:
            content = registry.get_reference(args["name"], ref)
            if content:
                return {"name": args["name"], "ref": ref, "content": content}
            return {"error": f"Reference not found: {ref}", "available": registry.list_references(args["name"])}
        content = registry.get_skill_content(args["name"])
        if content:
            return {"name": args["name"], "content": content}
        return {"error": f"Skill not found: {args['name']}"}

    async def _handle_uskill_refs(self, args: dict) -> dict:
        registry = self._get_registry()
        refs = registry.list_references(args["name"])
        return {"name": args["name"], "references": refs, "count": len(refs)}

    async def _handle_uskill_search(self, args: dict) -> dict:
        registry = self._get_registry()
        results = registry.search_skills(args["query"])
        return {"results": [s.to_dict() for s in results], "count": len(results)}

    # --- WORKSPACE ---

    async def _handle_build(self, args: dict) -> dict:
        from locapb.graph.incremental import full_build
        from locapb.skills.generator import SkillGenerator

        stats = full_build(self.workspace.repo_path, self.graph, self.config, force=args.get("force", False))
        gen = SkillGenerator(self.graph, self.memory, self.workspace.skills_dir)
        skill_stats = gen.generate_all(trigger="build")
        return {"build": "complete", **stats, "skills": skill_stats}

    async def _handle_update(self, args: dict) -> dict:
        from locapb.graph.incremental import incremental_update
        stats = incremental_update(self.workspace.repo_path, self.graph, self.config)
        return {"update": "complete", **stats}

    async def _handle_snapshot(self, args: dict) -> dict:
        import json as _json
        data = {"graph_stats": self.graph.get_stats(), "memory_stats": self.memory.get_stats()}
        self.memory.conn.execute(
            "INSERT INTO context_snapshots (label, data_json, tokens) VALUES (?, ?, ?)",
            (args.get("label", "auto"), _json.dumps(data), estimate_tokens(_json.dumps(data))),
        )
        self.memory.conn.commit()
        return {"snapshot": "saved", "label": args.get("label", "auto")}

    async def _handle_config(self, args: dict) -> dict:
        key = args.get("key")
        if key:
            return {"key": key, "value": self.config.get(key)}
        return {"config": self.config.data}

    async def run(self) -> None:
        async with stdio_server() as (read_stream, write_stream):
            await self.server.run(read_stream, write_stream, self.server.create_initialization_options())


async def run_server(workspace_path: Path | None = None) -> None:
    workspace = Workspace.detect(workspace_path)
    if workspace is None:
        raise RuntimeError("Could not detect workspace. Run `locapb init` first.")
    if not workspace.is_initialized():
        raise RuntimeError(f"Workspace not initialized at {workspace.repo_path}. Run `locapb init` first.")
    server = LocapbServer(workspace)
    await server.run()
