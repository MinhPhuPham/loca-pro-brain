"""Codex integration. Generates config.toml MCP entry + AGENTS.md instruction."""

from __future__ import annotations

from pathlib import Path

AGENTS_MD_CONTENT = """# Agent Instructions

## locapb — Code Context Server

RULE: Before reading files or writing code, call `locapb_analyze` with your task description.
This gives you the code graph, relevant decisions, conventions, and patterns — so you can
complete the task correctly in ONE prompt instead of several.

### Available Tools (via MCP)
- `locapb_analyze(task)` — Get full context package (graph + memory + skills)
- `locapb_remember(decision)` — Store an important decision
- `locapb_feedback(outcome)` — Report success/failure to improve future suggestions
- `locapb_graph_search(pattern)` — Search for functions/classes by name
- `locapb_graph_impact(target)` — Get blast radius for a target
- `locapb_status()` — Check workspace health
"""


def install_codex(repo_path: Path, locapb_bin: str = "locapb") -> dict:
    """Install locapb integration for Codex.

    Creates:
    - .codex/config.toml with MCP server entry
    - AGENTS.md with system instruction
    """
    results = {}

    # Write AGENTS.md
    agents_path = repo_path / "AGENTS.md"
    if agents_path.exists():
        existing = agents_path.read_text()
        if "locapb" not in existing:
            with open(agents_path, "a") as f:
                f.write("\n\n" + AGENTS_MD_CONTENT)
            results["agents_md"] = "appended"
        else:
            results["agents_md"] = "already present"
    else:
        agents_path.write_text(AGENTS_MD_CONTENT)
        results["agents_md"] = "created"

    # Write .codex/config.toml
    codex_dir = repo_path / ".codex"
    codex_dir.mkdir(exist_ok=True)
    config_path = codex_dir / "config.toml"

    mcp_entry = f"""
[mcp_servers.locapb]
command = "{locapb_bin}"
args = ["serve"]
startup_timeout_sec = 10
tool_timeout_sec = 30
enabled = true
"""

    if config_path.exists():
        existing = config_path.read_text()
        if "locapb" not in existing:
            with open(config_path, "a") as f:
                f.write("\n" + mcp_entry)
            results["config_toml"] = "appended"
        else:
            results["config_toml"] = "already present"
    else:
        config_path.write_text(mcp_entry.strip() + "\n")
        results["config_toml"] = "created"

    return results
