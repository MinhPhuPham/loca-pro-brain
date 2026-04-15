"""CLI for locapb. Commands: init, build, update, serve, status."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import click

from locapb.core.config import DEFAULT_GLOBAL_DIR, load_config
from locapb.core.workspace import Workspace


@click.group()
@click.version_option(package_name="locapb")
def main() -> None:
    """locapb — Local-first MCP server for AI coding agents.

    Builds persistent code graph + memory + auto-generated skills per workspace,
    so network LLMs finish correctly in ONE prompt instead of ten.
    """
    pass


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--stack", default="", help="Tech stack description (e.g. 'Python, FastAPI, PostgreSQL')")
@click.option("--team", default="", help="Team members (e.g. 'Alice (frontend), Kai (backend)')")
def init(path: str, stack: str, team: str) -> None:
    """Initialize a locapb workspace for the current project."""
    workspace = Workspace.detect(Path(path))
    if workspace is None:
        click.echo("Error: Could not detect project root.", err=True)
        sys.exit(1)

    workspace.ensure_dirs()
    workspace.init_identity(stack=stack, team=team)

    click.echo(f"Initialized locapb workspace for: {workspace.name}")
    click.echo(f"  Repo: {workspace.repo_path}")
    click.echo(f"  Data: {workspace.workspace_dir}")
    click.echo(f"  Hash: {workspace.hash}")
    click.echo()
    click.echo("Next steps:")
    click.echo("  locapb build    # Build the code graph")
    click.echo("  locapb serve    # Start the MCP server")


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--force", is_flag=True, help="Force rebuild all files (ignore cache)")
def build(path: str, force: bool) -> None:
    """Build the code graph for the current project."""
    from locapb.graph.incremental import full_build
    from locapb.graph.store import GraphStore

    workspace = _get_workspace(path)
    config = load_config(workspace_path=workspace.repo_path)
    graph = GraphStore(workspace.graph_db_path)

    click.echo(f"Building code graph for: {workspace.name}")
    click.echo(f"  Languages: {', '.join(config.languages)}")
    click.echo()

    def progress(current: int, total: int, file: str) -> None:
        click.echo(f"  [{current}/{total}] {file}", nl=False)
        click.echo("\r", nl=False)

    stats = full_build(workspace.repo_path, graph, config, force=force, progress_callback=progress)
    click.echo()  # Clear progress line
    click.echo()
    click.echo("Build complete:")
    click.echo(f"  Total files:   {stats['total_files']}")
    click.echo(f"  Parsed:        {stats['parsed']}")
    click.echo(f"  Skipped:       {stats['skipped']} (unchanged)")
    click.echo(f"  Errors:        {stats['errors']}")
    click.echo(f"  Total nodes:   {stats['total_nodes']}")
    click.echo(f"  Total edges:   {stats['total_edges']}")

    # Cross-file call resolution (multi-pass: each pass unlocks more matches)
    click.echo()
    click.echo("Resolving cross-file calls...")
    from locapb.graph.resolver import resolve_calls
    total_resolved = 0
    total_inferred = 0
    for pass_num in range(3):
        resolve_stats = resolve_calls(graph)
        total_resolved += resolve_stats["resolved"]
        total_inferred += resolve_stats["inferred"]
        if resolve_stats["resolved"] + resolve_stats["inferred"] == 0:
            break  # No more progress
    click.echo(f"  Resolved: {total_resolved} | Inferred: {total_inferred}")

    # Community detection
    click.echo("Detecting communities...")
    from locapb.graph.communities import detect_communities
    num_communities = detect_communities(graph)
    click.echo(f"  Communities: {num_communities}")

    # Risk scoring
    click.echo("Computing risk scores...")
    from locapb.graph.risk import update_risk_scores
    risk_count = update_risk_scores(graph)
    click.echo(f"  Scored: {risk_count} nodes")

    # Flow detection
    click.echo("Detecting execution flows...")
    from locapb.graph.flows import detect_and_store_flows
    flow_count = detect_and_store_flows(graph)
    click.echo(f"  Flows: {flow_count}")

    # God nodes
    from locapb.graph.god_nodes import get_god_nodes
    gods = get_god_nodes(graph, top_n=5)
    if gods:
        click.echo(f"  God nodes: {', '.join(g['name'] for g in gods)}")

    # Generate skills + GRAPH_REPORT
    click.echo()
    click.echo("Generating skill files...")
    from locapb.memory.store import MemoryStore
    from locapb.skills.generator import SkillGenerator

    memory = MemoryStore(workspace.memory_db_path)
    gen = SkillGenerator(graph, memory, workspace.skills_dir)
    skill_stats = gen.generate_all(trigger="build")

    # GRAPH_REPORT.md (graphify pattern)
    from locapb.skills.report import generate_graph_report
    generate_graph_report(graph, workspace.skills_dir)
    skill_stats["generated"].append("GRAPH_REPORT.md")
    skill_stats["count"] += 1

    # Interactive HTML graph (graphify pattern)
    from locapb.graph.export_html import export_graph_html
    html_path = workspace.workspace_dir / "graph.html"
    export_graph_html(graph, html_path, title=workspace.name)
    skill_stats["generated"].append("graph.html")
    skill_stats["count"] += 1

    click.echo(f"  Generated: {skill_stats['count']} files")
    for fname in skill_stats["generated"]:
        click.echo(f"    - {fname}")
    click.echo(f"  Graph HTML: {html_path}")

    # Ingest project docs + commit messages into memory
    click.echo()
    click.echo("Ingesting project knowledge...")
    from locapb.memory.vectors import create_vector_backend
    vectors = create_vector_backend(workspace.workspace_dir)

    from locapb.memory.learning import learn_from_docs, learn_from_commits, reconcile_knowledge
    doc_stats = learn_from_docs(workspace.repo_path, memory, vectors)
    click.echo(f"  Docs: {doc_stats['files_scanned']} files → {doc_stats['sections_stored']} sections, {doc_stats['facts_extracted']} facts")

    commit_stats = learn_from_commits(workspace.repo_path, memory, vectors)
    click.echo(f"  Commits: {commit_stats['commits_processed']} → {commit_stats['decisions_extracted']} decisions, {commit_stats['facts_extracted']} facts")

    # Reconcile: invalidate stale knowledge
    recon_stats = reconcile_knowledge(graph, memory)
    if any(v > 0 for v in recon_stats.values()):
        click.echo(f"  Reconciled: {recon_stats['facts_invalidated']} stale facts, {recon_stats['decisions_archived']} stale decisions")

    memory.close()
    graph.close()


@main.command(name="graph")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--open", "open_browser", is_flag=True, help="Open in browser after generating")
def graph_html(path: str, open_browser: bool) -> None:
    """Generate and open interactive HTML graph visualization."""
    from locapb.graph.export_html import export_graph_html
    from locapb.graph.store import GraphStore

    workspace = _get_workspace(path)
    graph = GraphStore(workspace.graph_db_path)

    html_path = workspace.workspace_dir / "graph.html"
    export_graph_html(graph, html_path, title=workspace.name)
    click.echo(f"Graph HTML: {html_path}")

    graph.close()

    if open_browser:
        import webbrowser
        webbrowser.open(f"file://{html_path}")
        click.echo("Opened in browser.")


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--since", default="HEAD~1", help="Git ref to compare against")
@click.option("--use-llm", is_flag=True, help="Use local LLM (Ollama) to understand changes")
def learn(path: str, since: str, use_llm: bool) -> None:
    """Learn from code changes. Reads git diff → maps to graph → stores to memory.

    This is the core learning loop. After working on code, run this to teach
    locapb what changed and what it means. Next session starts with context
    instead of re-reading code.
    """
    from locapb.core.providers import create_provider
    from locapb.graph.store import GraphStore
    from locapb.memory.learning import learn_from_changes
    from locapb.memory.store import MemoryStore
    from locapb.memory.vectors import create_vector_backend

    workspace = _get_workspace(path)
    config = load_config(workspace_path=workspace.repo_path)
    graph = GraphStore(workspace.graph_db_path)
    memory = MemoryStore(workspace.memory_db_path)
    vectors = create_vector_backend(workspace.workspace_dir)

    provider = create_provider(config.data) if use_llm else None

    from locapb.core.security import sanitize_git_ref
    since = sanitize_git_ref(since)

    click.echo(f"Learning from changes (since {since})...")
    stats = learn_from_changes(
        repo_path=workspace.repo_path,
        graph=graph,
        memory=memory,
        vectors=vectors,
        provider=provider,
        since=since,
    )

    click.echo(f"  Files changed:      {stats['files_changed']}")
    click.echo(f"  Functions changed:   {stats['functions_changed']}")
    click.echo(f"  Functions affected:  {stats['functions_affected']}")
    click.echo(f"  Documents stored:    {stats['documents_stored']}")
    click.echo(f"  Facts stored:        {stats['facts_stored']}")
    click.echo(f"  Summary generated:   {stats['summary_generated']}")
    click.echo(f"  Graph updated:       {stats['graph_updated']}")

    graph.close()
    memory.close()


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--since", default="HEAD~1", help="Git ref to compare against")
def update(path: str, since: str) -> None:
    """Incremental update: re-parse only changed files."""
    from locapb.graph.incremental import incremental_update
    from locapb.graph.store import GraphStore

    workspace = _get_workspace(path)
    config = load_config(workspace_path=workspace.repo_path)
    graph = GraphStore(workspace.graph_db_path)

    stats = incremental_update(workspace.repo_path, graph, config, since=since)

    click.echo("Incremental update complete:")
    click.echo(f"  Changed files: {stats['changed_files']}")
    click.echo(f"  Parsed:        {stats['parsed']}")
    click.echo(f"  Deleted:       {stats['deleted']}")
    click.echo(f"  Errors:        {stats['errors']}")

    graph.close()


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def watch(path: str) -> None:
    """Watch for file changes and auto-update the graph."""
    from locapb.graph.incremental import watch as watch_files
    from locapb.graph.store import GraphStore

    workspace = _get_workspace(path)
    config = load_config(workspace_path=workspace.repo_path)
    graph = GraphStore(workspace.graph_db_path)

    def on_update(parsed: int, files: list[str]) -> None:
        click.echo(f"  Updated {parsed} files: {', '.join(f[:40] for f in files[:3])}")

    click.echo(f"Watching {workspace.name} for changes... (Ctrl+C to stop)")
    try:
        watch_files(workspace.repo_path, graph, config, callback=on_update)
    except KeyboardInterrupt:
        click.echo("\nStopped.")
    finally:
        graph.close()


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def gain(path: str) -> None:
    """Show token savings dashboard."""
    from locapb.graph.store import GraphStore
    from locapb.memory.store import MemoryStore

    workspace = _get_workspace(path)

    if not workspace.graph_db_path.exists():
        click.echo("No data yet. Run `locapb build` first.")
        return

    graph = GraphStore(workspace.graph_db_path)
    memory = MemoryStore(workspace.memory_db_path)

    stats = graph.get_stats()
    mstats = memory.get_stats()

    # Estimate savings
    total_nodes = stats["total_nodes"]
    total_files = stats["total_files"]
    total_prompts = mstats["total_prompts"]
    total_decisions = mstats["total_decisions"]

    # Without locapb: ~7K-23K tokens per prompt (avg 12K)
    # With locapb: ~1.5K-3.7K tokens per prompt (avg 2.5K)
    est_without = total_prompts * 12000
    est_with = total_prompts * 2500
    savings = est_without - est_with
    savings_pct = (savings / max(est_without, 1)) * 100

    click.echo(f"{'='*50}")
    click.echo(f"  locapb Token Savings Dashboard")
    click.echo(f"  Workspace: {workspace.name}")
    click.echo(f"{'='*50}")
    click.echo()
    click.echo(f"  Code Graph:  {total_nodes} nodes | {total_files} files | {stats['total_edges']} edges")
    click.echo(f"  Memory:      {total_decisions} decisions | {mstats['total_facts']} facts | {mstats['total_patterns']} patterns")
    click.echo(f"  Prompts:     {total_prompts} tracked")
    click.echo()

    if total_prompts > 0:
        click.echo(f"  Estimated Savings:")
        click.echo(f"    Without locapb:  ~{est_without:,} tokens ({total_prompts} prompts x ~12K avg)")
        click.echo(f"    With locapb:     ~{est_with:,} tokens ({total_prompts} prompts x ~2.5K avg)")
        click.echo(f"    Saved:           ~{savings:,} tokens ({savings_pct:.0f}%)")
        click.echo()

        # Success rate
        success = memory.conn.execute(
            "SELECT COUNT(*) FROM prompts WHERE outcome = 'success'"
        ).fetchone()[0]
        if total_prompts > 0:
            click.echo(f"  Success Rate: {success}/{total_prompts} ({success/total_prompts*100:.0f}%)")
    else:
        click.echo(f"  No prompts tracked yet. Use locapb_analyze to start saving tokens.")

    click.echo()

    # Skills
    skills_count = sum(1 for _ in workspace.skills_dir.rglob("*.md")) if workspace.skills_dir.exists() else 0
    click.echo(f"  Skill Files: {skills_count}")

    graph.close()
    memory.close()


@main.command(name="hook-context")
@click.option("--event", type=click.Choice(["pre", "post", "stop"]), required=True)
@click.option("--tool", default="")
@click.option("--cwd", default=".")
def hook_context(event: str, tool: str, cwd: str) -> None:
    """Handle hook events from AI agents (called by locapb-hook.cjs).

    pre:  inject graph/memory context before tool calls
    post: detect git mutations → trigger incremental learning
    stop: flush pending memory → run session learning
    """
    import sys

    # Read tool input from stdin (JSON from hook script)
    stdin_data = ""
    if not sys.stdin.isatty():
        stdin_data = sys.stdin.read()

    workspace = Workspace.detect(Path(cwd))
    if not workspace or not workspace.is_initialized():
        return

    if event == "stop":
        # Session ended — run full learning loop
        from locapb.core.providers import create_provider
        from locapb.graph.store import GraphStore
        from locapb.memory.learning import learn_from_changes
        from locapb.memory.store import MemoryStore
        from locapb.memory.vectors import create_vector_backend

        config = load_config(workspace_path=workspace.repo_path)
        graph = GraphStore(workspace.graph_db_path)
        memory = MemoryStore(workspace.memory_db_path)
        vectors = create_vector_backend(workspace.workspace_dir)
        provider = create_provider(config.data)

        learn_from_changes(
            repo_path=workspace.repo_path,
            graph=graph,
            memory=memory,
            vectors=vectors,
            provider=provider,
        )
        graph.close()
        memory.close()

    elif event == "post":
        # After Bash tool — check if git mutation happened
        if tool == "Bash" and stdin_data:
            try:
                data = json.loads(stdin_data)
                tool_input = data.get("tool_input", {})
                cmd = str(tool_input.get("command", ""))
                # Detect git mutations
                if any(kw in cmd for kw in ("git commit", "git merge", "git pull", "git rebase")):
                    from locapb.graph.store import GraphStore
                    from locapb.memory.learning import learn_from_changes
                    from locapb.memory.store import MemoryStore
                    from locapb.memory.vectors import create_vector_backend

                    config = load_config(workspace_path=workspace.repo_path)
                    graph = GraphStore(workspace.graph_db_path)
                    memory = MemoryStore(workspace.memory_db_path)
                    vectors = create_vector_backend(workspace.workspace_dir)

                    learn_from_changes(
                        repo_path=workspace.repo_path,
                        graph=graph,
                        memory=memory,
                        vectors=vectors,
                    )
                    graph.close()
                    memory.close()
            except (json.JSONDecodeError, TypeError):
                pass

    elif event == "pre":
        # F7: Before tool call — inject graph context for file read/edit tools
        if tool in ("Read", "Edit", "Write", "Grep", "Glob"):
            try:
                from locapb.graph.store import GraphStore

                data = json.loads(stdin_data) if stdin_data else {}
                tool_input = data.get("tool_input", {})

                # Extract file path from tool input
                file_path = tool_input.get("file_path") or tool_input.get("path") or ""
                if not file_path:
                    return

                if not workspace.graph_db_path.exists():
                    return

                graph = GraphStore(workspace.graph_db_path)
                # Find nodes in the file being read/edited
                nodes = graph.get_nodes_by_file(str(file_path))
                if nodes:
                    context_parts = []
                    for n in nodes[:5]:
                        callers = graph.get_callers(n.qualified_name)
                        tests = graph.get_tests_for(n.qualified_name)
                        context_parts.append(
                            f"• {n.name} ({n.kind}) risk={n.risk_score:.1f} "
                            f"callers={len(callers)} tests={len(tests)}"
                        )
                    context = "locapb context for " + file_path + ":\n" + "\n".join(context_parts)
                    print(json.dumps({"context": context}))
                graph.close()
            except Exception:
                pass


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def serve(path: str) -> None:
    """Start the MCP server (stdio transport)."""
    from locapb.server.main import run_server

    workspace = _get_workspace(path)
    asyncio.run(run_server(workspace.repo_path))


@main.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def status(path: str) -> None:
    """Show workspace status and statistics."""
    from locapb.graph.store import GraphStore
    from locapb.memory.store import MemoryStore

    workspace = _get_workspace(path)

    click.echo(f"Workspace: {workspace.name}")
    click.echo(f"  Path: {workspace.repo_path}")
    click.echo(f"  Data: {workspace.workspace_dir}")
    click.echo(f"  Initialized: {workspace.is_initialized()}")
    click.echo()

    if workspace.graph_db_path.exists():
        graph = GraphStore(workspace.graph_db_path)
        stats = graph.get_stats()
        langs = graph.get_language_distribution()
        click.echo("Code Graph:")
        click.echo(f"  Nodes: {stats['total_nodes']}")
        click.echo(f"  Edges: {stats['total_edges']}")
        click.echo(f"  Files: {stats['total_files']}")
        click.echo(f"  Communities: {stats['total_communities']}")
        if langs:
            click.echo(f"  Languages: {', '.join(f'{l} ({c})' for l, c in langs.items())}")
        click.echo(f"  By kind: {json.dumps(stats['nodes_by_kind'])}")
        graph.close()
    else:
        click.echo("Code Graph: not built yet (run `locapb build`)")

    click.echo()

    if workspace.memory_db_path.exists():
        memory = MemoryStore(workspace.memory_db_path)
        mstats = memory.get_stats()
        click.echo("Memory:")
        click.echo(f"  Prompts: {mstats['total_prompts']}")
        click.echo(f"  Decisions: {mstats['total_decisions']}")
        click.echo(f"  Entities: {mstats['total_entities']}")
        click.echo(f"  Facts: {mstats['total_facts']}")
        click.echo(f"  Patterns: {mstats['total_patterns']}")
        click.echo(f"  Active plans: {mstats['active_plans']}")
        memory.close()
    else:
        click.echo("Memory: no data yet")


@main.group()
def hooks() -> None:
    """Install hooks for AI agents (Claude Code, Cursor, Codex)."""
    pass


@hooks.command()
def install() -> None:
    """Install locapb hooks into Claude Code (PreToolUse + PostToolUse + Stop)."""
    from locapb.hooks.claude_code import install_hooks, install_mcp

    click.echo("Installing locapb hooks for Claude Code...")
    result = install_hooks()
    click.echo(f"  Hook script: {result['hook_script']}")
    click.echo(f"  Settings:    {result['settings_updated']}")
    click.echo(f"  Events:      {', '.join(result['events'])}")
    click.echo()

    click.echo("Registering MCP server...")
    mcp_result = install_mcp()
    if mcp_result.get("registered"):
        click.echo(f"  MCP registered: {mcp_result['command']}")
    else:
        click.echo(f"  MCP registration: manual setup needed")
        click.echo(f"  Run: claude mcp add locapb -- locapb serve")

    click.echo()
    click.echo("Done. Restart Claude Code to activate.")


@hooks.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def codex(path: str) -> None:
    """Install locapb integration for Codex (.codex/config.toml + AGENTS.md)."""
    from locapb.hooks.codex import install_codex

    result = install_codex(Path(path).resolve())
    click.echo("Codex integration installed:")
    for key, status in result.items():
        click.echo(f"  {key}: {status}")


@hooks.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
def cursor(path: str) -> None:
    """Install locapb integration for Cursor (.cursor/mcp.json + .cursorrules)."""
    from locapb.hooks.cursor import install_cursor

    result = install_cursor(Path(path).resolve())
    click.echo("Cursor integration installed:")
    for key, status in result.items():
        click.echo(f"  {key}: {status}")


@hooks.command(name="show-config")
def show_config() -> None:
    """Print MCP config JSON for manual setup with any agent."""
    from locapb.hooks.generic import print_config

    click.echo(print_config())


@main.group()
def skills() -> None:
    """Manage skills: sync repo, index, suggest for your project."""
    pass


@skills.command()
def sync() -> None:
    """Clone or update the claude-skills repo locally (one-time, then git pull to update)."""
    from locapb.catalog.fetcher import sync_skills_repo, index_skills_from_disk, save_catalog

    click.echo("Syncing claude-skills repo...")
    result = sync_skills_repo()
    click.echo(f"  Action: {result['action']}")
    click.echo(f"  Path: {result['path']}")
    if result.get("error"):
        click.echo(f"  Warning: {result['error']}")
    click.echo()

    # Auto-index after sync
    click.echo("Indexing skills from local repo...")
    skills_list = index_skills_from_disk()

    catalog_path = save_catalog(skills_list)

    domains: dict[str, int] = {}
    for s in skills_list:
        domains[s.domain] = domains.get(s.domain, 0) + 1

    click.echo(f"Indexed {len(skills_list)} skills:")
    for domain, count in sorted(domains.items(), key=lambda x: -x[1]):
        click.echo(f"  {domain}: {count}")
    click.echo()
    click.echo(f"Catalog saved to: {catalog_path}")


@skills.command()
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root path")
@click.option("--top", default=10, help="Number of suggestions")
@click.option("--use-llm", is_flag=True, help="Use local LLM (Ollama) for semantic matching")
def suggest(path: str, top: int, use_llm: bool) -> None:
    """Suggest skills from the catalog that match your project."""
    from locapb.brain.skill_suggester import profile_repo, suggest_skills, suggest_skills_keyword
    from locapb.catalog.fetcher import load_catalog, get_default_catalog_path
    from locapb.core.providers import create_provider
    from locapb.graph.store import GraphStore

    workspace = _get_workspace(path)

    catalog_path = get_default_catalog_path()
    catalog = load_catalog(catalog_path)
    if not catalog:
        click.echo("No skill catalog found. Run `locapb skills fetch` first.", err=True)
        sys.exit(1)

    graph = GraphStore(workspace.graph_db_path)
    profile = profile_repo(graph, workspace.repo_path)

    click.echo(f"Project: {workspace.name}")
    click.echo(f"  Languages: {', '.join(profile.languages.keys())}")
    click.echo(f"  Frameworks: {', '.join(profile.frameworks) or 'none detected'}")
    click.echo(f"  Type: {profile.project_type}")
    click.echo(f"  Keywords: {', '.join(profile.keywords[:10])}")
    click.echo()

    if use_llm:
        config = load_config(workspace_path=workspace.repo_path)
        provider = create_provider(config.data)
        matches = asyncio.run(suggest_skills(profile, catalog, provider=provider, top_k=top))
    else:
        matches = suggest_skills_keyword(profile, catalog, top_k=top)

    click.echo(f"Top {len(matches)} suggested skills:")
    click.echo()
    for i, m in enumerate(matches, 1):
        click.echo(f"  {i}. {m.skill.name} ({m.skill.domain}) — score: {m.score:.2f}")
        if m.skill.description:
            click.echo(f"     {m.skill.description[:120]}")
        if m.reasons:
            click.echo(f"     Reasons: {', '.join(m.reasons)}")
        click.echo(f"     Install: {m.install_command}")
        click.echo()

    graph.close()


@skills.command(name="install")
@click.argument("source")
@click.option("--language", "-l", default=None, help="Language/framework: swiftui, kotlin, python...")
@click.option("--tags", "-t", default=None, help="Comma-separated tags")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_install(source: str, language: str | None, tags: str | None, path: str) -> None:
    """Install a skill from GitHub repo or local path.

    Examples:
        locapb skills install AvdLee/SwiftUI-Agent-Skill/swiftui-expert-skill -l swiftui
        locapb skills install alirezarezvani/claude-skills/engineering-team/code-reviewer
        locapb skills install /local/path/to/my-skill -l python
    """
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)
    tag_list = [t.strip() for t in tags.split(",")] if tags else []

    try:
        if source.startswith("/") or source.startswith("."):
            # Local path
            skill = registry.install_from_local(
                Path(source), language=language, tags=tag_list,
            )
        else:
            # GitHub repo
            skill = registry.install_from_github(
                source, language=language, tags=tag_list,
            )

        click.echo(f"Installed: {skill.name}")
        click.echo(f"  Source:     {skill.source}")
        click.echo(f"  Language:   {skill.language or 'general'}")
        click.echo(f"  Path:       {skill.path}")
        if skill.description:
            click.echo(f"  Desc:       {skill.description[:120]}")
        if skill.has_references:
            click.echo(f"  References: {skill.reference_count} files")
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@skills.command(name="remove")
@click.argument("name")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_remove(name: str, path: str) -> None:
    """Remove an installed skill."""
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)

    if registry.uninstall(name):
        click.echo(f"Removed: {name}")
    else:
        click.echo(f"Not found: {name}", err=True)


@skills.command(name="list")
@click.option("--language", "-l", default=None, help="Filter by language")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_list(language: str | None, path: str) -> None:
    """List installed skills."""
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)
    skills_found = registry.list_skills(language=language)

    if not skills_found:
        click.echo("No skills installed. Use `locapb skills install` to add one.")
        return

    click.echo(f"Installed skills ({len(skills_found)}):")
    click.echo()
    for s in skills_found:
        lang_tag = f" [{s.language}]" if s.language else ""
        refs = f" ({s.reference_count} refs)" if s.has_references else ""
        click.echo(f"  {s.name}{lang_tag}{refs}")
        if s.description:
            click.echo(f"    {s.description[:100]}")
        click.echo(f"    Source: {s.source}")
        click.echo()


@skills.command(name="read")
@click.argument("name")
@click.option("--ref", default=None, help="Read a specific reference file instead of SKILL.md")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_read(name: str, ref: str | None, path: str) -> None:
    """Read a skill's content (SKILL.md or a reference file)."""
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)

    if ref:
        content = registry.get_reference(name, ref)
        if content:
            click.echo(content)
        else:
            click.echo(f"Reference not found: {name}/references/{ref}", err=True)
            available = registry.list_references(name)
            if available:
                click.echo(f"Available: {', '.join(available)}")
    else:
        content = registry.get_skill_content(name)
        if content:
            click.echo(content)
        else:
            click.echo(f"Skill not found: {name}", err=True)


@skills.command(name="refs")
@click.argument("name")
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_refs(name: str, path: str) -> None:
    """List reference files for an installed skill."""
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)
    refs = registry.list_references(name)

    if refs:
        click.echo(f"References for {name} ({len(refs)}):")
        for r in refs:
            click.echo(f"  {r}")
    else:
        click.echo(f"No references found for: {name}")


@skills.command(name="update")
@click.argument("name", required=False)
@click.option("--path", type=click.Path(exists=True), default=".", help="Project root")
def skills_update(name: str | None, path: str) -> None:
    """Update a skill (or all skills) from their sources."""
    from locapb.skills_control.registry import SkillsRegistry

    workspace = _get_workspace(path)
    registry = SkillsRegistry(workspace.workspace_dir)

    if name:
        skill = registry.update_skill(name)
        if skill:
            click.echo(f"Updated: {skill.name}")
        else:
            click.echo(f"Not found: {name}", err=True)
    else:
        updated = registry.update_all()
        click.echo(f"Updated {len(updated)} skills: {', '.join(updated) if updated else 'none'}")


def _get_workspace(path: str) -> Workspace:
    """Get and validate workspace."""
    workspace = Workspace.detect(Path(path))
    if workspace is None:
        click.echo("Error: Could not detect project root.", err=True)
        sys.exit(1)
    if not workspace.is_initialized():
        click.echo(f"Error: Workspace not initialized. Run `locapb init` first.", err=True)
        sys.exit(1)
    return workspace


if __name__ == "__main__":
    main()
