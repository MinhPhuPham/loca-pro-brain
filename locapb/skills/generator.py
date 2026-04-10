"""Skill file generator orchestrator. Auto-generates LLM-optimized markdown from code graph + memory."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from locapb.core.tokens import estimate_tokens, truncate_to_tokens
from locapb.graph.store import GraphStore
from locapb.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class SkillGenerator:
    """Orchestrates generation of all skill files from graph + memory data."""

    def __init__(
        self,
        graph: GraphStore,
        memory: MemoryStore,
        skills_dir: Path,
    ):
        self.graph = graph
        self.memory = memory
        self.skills_dir = skills_dir
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        (self.skills_dir / "modules").mkdir(exist_ok=True)
        (self.skills_dir / "entities").mkdir(exist_ok=True)
        (self.skills_dir / "plans").mkdir(exist_ok=True)

    def generate_all(self, trigger: str = "build") -> dict:
        """Generate all skill files. Returns stats."""
        generated = []

        arch = self._generate_architecture()
        if arch:
            generated.append("ARCHITECTURE.md")

        conv = self._generate_conventions()
        if conv:
            generated.append("CONVENTIONS.md")

        deps = self._generate_dependency_map()
        if deps:
            generated.append("DEPENDENCY-MAP.md")

        risks = self._generate_risk_zones()
        if risks:
            generated.append("RISK-ZONES.md")

        testmap = self._generate_test_map()
        if testmap:
            generated.append("TEST-MAP.md")

        workflows = self._generate_workflows()
        if workflows:
            generated.append("WORKFLOWS.md")

        errors = self._generate_error_patterns()
        if errors:
            generated.append("ERROR-PATTERNS.md")

        # Module docs
        modules = self._generate_module_docs()
        generated.extend(modules)

        # Track metadata
        for filename in generated:
            path = filename if "/" in filename else filename
            content = (self.skills_dir / path).read_text() if (self.skills_dir / path).exists() else ""
            self.memory.upsert_skill_meta(
                file_path=path,
                trigger=trigger,
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
            )

        return {"generated": generated, "count": len(generated), "trigger": trigger}

    def _write_skill(self, filename: str, content: str, max_tokens: int) -> bool:
        """Write a skill file, truncating to token budget."""
        if not content.strip():
            return False
        truncated = truncate_to_tokens(content, max_tokens)
        path = self.skills_dir / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(truncated)
        logger.info("Generated %s (%d tokens)", filename, estimate_tokens(truncated))
        return True

    def _generate_architecture(self) -> bool:
        """Generate ARCHITECTURE.md from graph communities and overall structure."""
        stats = self.graph.get_stats()
        langs = self.graph.get_language_distribution()
        communities = self.graph.get_all_communities()

        lines = ["# Architecture Overview", ""]

        # Summary
        lines.append(f"**{stats['total_nodes']} code entities** across **{stats['total_files']} files**")
        if langs:
            lines.append(f"Languages: {', '.join(f'{l} ({c})' for l, c in langs.items())}")
        lines.append(f"Functions: {stats['nodes_by_kind'].get('Function', 0)} | "
                     f"Classes: {stats['nodes_by_kind'].get('Class', 0)} | "
                     f"Tests: {stats['nodes_by_kind'].get('Test', 0)}")
        lines.append("")

        # Communities / modules
        if communities:
            lines.append("## Modules")
            for c in communities[:10]:
                lines.append(f"- **{c.name or f'Community {c.id}'}**: "
                            f"{c.node_count} nodes, {c.file_count} files "
                            f"(cohesion: {c.cohesion:.2f})")
        else:
            # Fallback: group by directory
            lines.append("## File Structure")
            file_paths = self.graph.get_all_file_paths()
            dirs: dict[str, int] = {}
            for fp in file_paths:
                parts = fp.split("/")
                dir_name = parts[0] if len(parts) > 1 else "."
                dirs[dir_name] = dirs.get(dir_name, 0) + 1
            for dir_name, count in sorted(dirs.items(), key=lambda x: -x[1])[:15]:
                lines.append(f"- `{dir_name}/` — {count} files")

        lines.append("")

        # Active decisions
        decisions = self.memory.get_active_decisions(categories=["architecture"], limit=5)
        if decisions:
            lines.append("## Architectural Decisions")
            for d in decisions:
                lines.append(f"- {d.decision} ({d.timestamp[:10]})")

        return self._write_skill("ARCHITECTURE.md", "\n".join(lines), max_tokens=800)

    def _generate_conventions(self) -> bool:
        """Generate CONVENTIONS.md from code patterns + memory decisions."""
        lines = ["# Conventions", ""]

        # Convention decisions from memory
        decisions = self.memory.get_active_decisions(categories=["convention"], limit=10)
        if decisions:
            lines.append("## Explicit Conventions")
            for d in decisions:
                lines.append(f"- **{d.topic}**: {d.decision}")
            lines.append("")

        # Detected patterns from code
        lines.append("## Detected Patterns")

        # Import style
        edges = self.graph.conn.execute(
            "SELECT target_qualified FROM edges WHERE kind = 'IMPORTS_FROM' LIMIT 20"
        ).fetchall()
        if edges:
            relative = sum(1 for e in edges if e["target_qualified"].startswith("."))
            absolute = len(edges) - relative
            lines.append(f"- Import style: {'relative' if relative > absolute else 'absolute'} "
                        f"({absolute} absolute, {relative} relative)")

        # Test patterns
        test_count = self.graph.count_nodes(kind="Test")
        func_count = self.graph.count_nodes(kind="Function")
        if func_count > 0:
            coverage = test_count / func_count * 100
            lines.append(f"- Test coverage: {test_count} tests / {func_count} functions ({coverage:.0f}%)")

        # Naming patterns
        names = self.graph.conn.execute(
            "SELECT name FROM nodes WHERE kind = 'Function' LIMIT 50"
        ).fetchall()
        if names:
            snake = sum(1 for n in names if "_" in n["name"])
            camel = sum(1 for n in names if any(c.isupper() for c in n["name"][1:]) and "_" not in n["name"])
            if snake > camel:
                lines.append(f"- Naming: snake_case ({snake}/{len(names)} functions)")
            elif camel > snake:
                lines.append(f"- Naming: camelCase ({camel}/{len(names)} functions)")

        # Tool decisions
        tool_decisions = self.memory.get_active_decisions(categories=["tool"], limit=5)
        if tool_decisions:
            lines.append("")
            lines.append("## Tool Choices")
            for d in tool_decisions:
                lines.append(f"- **{d.topic}**: {d.decision}")

        return self._write_skill("CONVENTIONS.md", "\n".join(lines), max_tokens=300)

    def _generate_dependency_map(self) -> bool:
        """Generate DEPENDENCY-MAP.md from import edges."""
        lines = ["# Dependency Map", ""]

        # Most imported modules (internal)
        rows = self.graph.conn.execute("""
            SELECT target_qualified, COUNT(*) as cnt
            FROM edges WHERE kind = 'IMPORTS_FROM'
            GROUP BY target_qualified ORDER BY cnt DESC LIMIT 15
        """).fetchall()

        if not rows:
            return False

        lines.append("## Most Imported (internal)")
        for r in rows:
            lines.append(f"- `{r['target_qualified']}` — imported {r['cnt']}x")

        # Files with most dependencies
        lines.append("")
        lines.append("## Files with Most Dependencies")
        rows2 = self.graph.conn.execute("""
            SELECT n.file_path, COUNT(DISTINCT e.target_qualified) as dep_count
            FROM nodes n
            JOIN edges e ON e.source_qualified = n.qualified_name
            WHERE e.kind = 'IMPORTS_FROM' AND n.kind = 'File'
            GROUP BY n.file_path ORDER BY dep_count DESC LIMIT 10
        """).fetchall()
        for r in rows2:
            lines.append(f"- `{r['file_path']}` — {r['dep_count']} dependencies")

        return self._write_skill("DEPENDENCY-MAP.md", "\n".join(lines), max_tokens=300)

    def _generate_risk_zones(self) -> bool:
        """Generate RISK-ZONES.md from risk scores."""
        lines = ["# Risk Zones", ""]

        # Highest risk nodes
        rows = self.graph.conn.execute(
            "SELECT qualified_name, kind, file_path, risk_score FROM nodes WHERE risk_score > 0.5 ORDER BY risk_score DESC LIMIT 15"
        ).fetchall()

        if not rows:
            # Fallback: most-called functions (high blast radius)
            lines.append("## High Blast Radius (Most Callers)")
            rows = self.graph.conn.execute("""
                SELECT target_qualified, COUNT(*) as caller_count
                FROM edges WHERE kind = 'CALLS'
                GROUP BY target_qualified ORDER BY caller_count DESC LIMIT 10
            """).fetchall()
            if not rows:
                return False
            for r in rows:
                lines.append(f"- `{r['target_qualified']}` — {r['caller_count']} callers")
        else:
            lines.append("## High Risk Nodes")
            for r in rows:
                lines.append(f"- `{r['qualified_name']}` ({r['kind']}) — "
                            f"risk: {r['risk_score']:.2f} | {r['file_path']}")

        # Untested functions
        lines.append("")
        lines.append("## Untested (No TESTED_BY Edge)")
        untested = self.graph.conn.execute("""
            SELECT n.qualified_name, n.file_path
            FROM nodes n
            WHERE n.kind = 'Function'
            AND n.qualified_name NOT IN (
                SELECT target_qualified FROM edges WHERE kind = 'TESTED_BY'
            )
            LIMIT 15
        """).fetchall()
        for r in untested:
            lines.append(f"- `{r['qualified_name']}` ({r['file_path']})")

        return self._write_skill("RISK-ZONES.md", "\n".join(lines), max_tokens=200)

    def _generate_test_map(self) -> bool:
        """Generate TEST-MAP.md from TESTED_BY edges."""
        lines = ["# Test Map", ""]

        # Test → target mappings
        rows = self.graph.conn.execute("""
            SELECT e.source_qualified as test_name, e.target_qualified as target_name,
                   n.file_path as test_file
            FROM edges e
            JOIN nodes n ON n.qualified_name = e.source_qualified
            WHERE e.kind = 'TESTED_BY'
            ORDER BY test_file
        """).fetchall()

        if not rows:
            lines.append("No test mappings detected yet.")
            return self._write_skill("TEST-MAP.md", "\n".join(lines), max_tokens=200)

        current_file = ""
        for r in rows:
            if r["test_file"] != current_file:
                current_file = r["test_file"]
                lines.append(f"\n## `{current_file}`")
            lines.append(f"- `{r['test_name'].split('::')[-1]}` → tests `{r['target_name']}`")

        # Summary
        test_count = self.graph.count_nodes(kind="Test")
        func_count = self.graph.count_nodes(kind="Function")
        lines.insert(2, f"**{test_count} tests** covering **{len(rows)} targets** "
                       f"out of **{func_count} functions**\n")

        return self._write_skill("TEST-MAP.md", "\n".join(lines), max_tokens=200)

    def _generate_module_docs(self) -> list[str]:
        """Generate per-community/directory module docs."""
        generated = []
        communities = self.graph.get_all_communities()

        if communities:
            for c in communities[:10]:
                filename = f"modules/{c.name or f'community_{c.id}'}.md"
                content = self._render_community_doc(c)
                if self._write_skill(filename, content, max_tokens=400):
                    generated.append(filename)
        else:
            # Fallback: group by top-level directory
            file_paths = self.graph.get_all_file_paths()
            dirs: dict[str, list[str]] = {}
            for fp in file_paths:
                parts = fp.split("/")
                dir_name = parts[0] if len(parts) > 1 else "root"
                dirs.setdefault(dir_name, []).append(fp)

            for dir_name, files in sorted(dirs.items(), key=lambda x: -len(x[1]))[:8]:
                filename = f"modules/{dir_name}.md"
                content = self._render_directory_doc(dir_name, files)
                if self._write_skill(filename, content, max_tokens=400):
                    generated.append(filename)

        return generated

    def _render_community_doc(self, community) -> str:
        """Render a module doc for a graph community."""
        nodes = self.graph.conn.execute(
            "SELECT * FROM nodes WHERE community_id = ? ORDER BY kind, name", (community.id,)
        ).fetchall()

        lines = [f"# {community.name or f'Community {community.id}'}", ""]
        lines.append(f"**{community.node_count} nodes**, **{community.file_count} files**, "
                    f"cohesion: {community.cohesion:.2f}")
        lines.append("")

        # Group by kind
        by_kind: dict[str, list] = {}
        for n in nodes:
            by_kind.setdefault(n["kind"], []).append(n)

        for kind in ("Class", "Function", "Test"):
            items = by_kind.get(kind, [])
            if items:
                lines.append(f"## {kind}s ({len(items)})")
                for n in items[:15]:
                    lines.append(f"- `{n['name']}` — {n['file_path']}:{n['line_start']}")

        return "\n".join(lines)

    def _render_directory_doc(self, dir_name: str, files: list[str]) -> str:
        """Render a module doc for a file directory."""
        lines = [f"# {dir_name}/", ""]
        lines.append(f"**{len(files)} files**")
        lines.append("")

        for fp in files[:10]:
            nodes = self.graph.get_nodes_by_file(fp)
            funcs = [n for n in nodes if n.kind == "Function"]
            classes = [n for n in nodes if n.kind == "Class"]
            tests = [n for n in nodes if n.kind == "Test"]

            lines.append(f"### `{fp}`")
            if classes:
                lines.append(f"Classes: {', '.join(c.name for c in classes)}")
            if funcs:
                lines.append(f"Functions: {', '.join(f.name for f in funcs[:10])}")
            if tests:
                lines.append(f"Tests: {', '.join(t.name for t in tests[:10])}")
            lines.append("")

        return "\n".join(lines)

    def _generate_workflows(self) -> bool:
        """Generate WORKFLOWS.md from success patterns in memory."""
        lines = ["# Workflows", ""]

        task_types = ["bug_fix", "feature", "refactor", "debug", "migration"]
        has_content = False

        for task_type in task_types:
            patterns = self.memory.get_patterns(task_type=task_type, min_effectiveness=0.3, limit=5)
            if not patterns:
                continue
            has_content = True

            avg_eff = sum(p.effectiveness for p in patterns) / len(patterns)
            total_hits = sum(p.hit_count for p in patterns)

            lines.append(f"## {task_type.replace('_', ' ').title()} Workflow "
                        f"(avg effectiveness: {avg_eff:.0%}, {total_hits} uses)")

            for i, p in enumerate(patterns, 1):
                lines.append(f"{i}. {p.pattern} (eff: {p.effectiveness:.1f}, {p.hit_count}x)")
            lines.append("")

        # Recent successful prompts as examples
        prompts = self.memory.conn.execute(
            "SELECT task_type, user_input FROM prompts WHERE outcome = 'success' ORDER BY timestamp DESC LIMIT 10"
        ).fetchall()
        if prompts:
            lines.append("## Recent Successes")
            for p in prompts:
                lines.append(f"- [{p['task_type'] or 'general'}] {p['user_input'][:100]}")

        if not has_content and not prompts:
            return False
        return self._write_skill("WORKFLOWS.md", "\n".join(lines), max_tokens=400)

    def _generate_error_patterns(self) -> bool:
        """Generate ERROR-PATTERNS.md from failure history in memory."""
        lines = ["# Error Patterns", ""]

        failed = self.memory.conn.execute(
            """SELECT task_type, user_input, outcome_note, files_touched, timestamp
               FROM prompts WHERE outcome = 'failed'
               ORDER BY timestamp DESC LIMIT 15"""
        ).fetchall()

        if not failed:
            return False

        lines.append(f"**{len(failed)} failures recorded**")
        lines.append("")

        for f in failed:
            lines.append(f"### {f['timestamp'][:10]} — {f['task_type'] or 'unknown'}")
            lines.append(f"Task: {f['user_input'][:120]}")
            if f["outcome_note"]:
                lines.append(f"Note: {f['outcome_note']}")
            if f["files_touched"]:
                import json
                try:
                    files = json.loads(f["files_touched"])
                    if files:
                        lines.append(f"Files: {', '.join(files[:5])}")
                except (json.JSONDecodeError, TypeError):
                    pass
            lines.append("")

        weak = self.memory.get_patterns(min_effectiveness=0.0, limit=20)
        weak = [p for p in weak if p.effectiveness < 0.4 and p.hit_count >= 2]
        if weak:
            lines.append("## Patterns That Don't Work")
            for p in weak:
                lines.append(f"- [{p.task_type}] {p.pattern} (eff: {p.effectiveness:.1f}, {p.hit_count}x)")

        return self._write_skill("ERROR-PATTERNS.md", "\n".join(lines), max_tokens=200)
