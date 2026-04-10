"""Cursor integration. Generates .cursor/mcp.json + .cursorrules instruction."""

from __future__ import annotations

import json
from pathlib import Path

CURSORRULES_CONTENT = """# locapb — Code Context Server

RULE: Before reading files or writing code, call the locapb_analyze MCP tool with your task description.
This gives you the code graph, relevant decisions, conventions, and patterns for this project.

Available MCP tools: locapb_analyze, locapb_remember, locapb_feedback, locapb_graph_search, locapb_graph_impact, locapb_status
"""


def install_cursor(repo_path: Path, locapb_bin: str = "locapb") -> dict:
    """Install locapb integration for Cursor.

    Creates:
    - .cursor/mcp.json with MCP server config
    - .cursorrules with system instruction
    """
    results = {}

    # Write .cursor/mcp.json
    cursor_dir = repo_path / ".cursor"
    cursor_dir.mkdir(exist_ok=True)
    mcp_path = cursor_dir / "mcp.json"

    mcp_config = {
        "mcpServers": {
            "locapb": {
                "command": locapb_bin,
                "args": ["serve"],
            }
        }
    }

    if mcp_path.exists():
        existing = json.loads(mcp_path.read_text())
        servers = existing.setdefault("mcpServers", {})
        if "locapb" not in servers:
            servers["locapb"] = mcp_config["mcpServers"]["locapb"]
            mcp_path.write_text(json.dumps(existing, indent=2))
            results["mcp_json"] = "appended"
        else:
            results["mcp_json"] = "already present"
    else:
        mcp_path.write_text(json.dumps(mcp_config, indent=2))
        results["mcp_json"] = "created"

    # Write .cursorrules
    rules_path = repo_path / ".cursorrules"
    if rules_path.exists():
        existing = rules_path.read_text()
        if "locapb" not in existing:
            with open(rules_path, "a") as f:
                f.write("\n\n" + CURSORRULES_CONTENT)
            results["cursorrules"] = "appended"
        else:
            results["cursorrules"] = "already present"
    else:
        rules_path.write_text(CURSORRULES_CONTENT)
        results["cursorrules"] = "created"

    return results
