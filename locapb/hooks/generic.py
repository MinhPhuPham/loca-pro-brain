"""Generic hook installer. Prints config JSON for manual setup with any MCP-compatible agent."""

from __future__ import annotations

import json


def get_mcp_config(locapb_bin: str = "locapb") -> dict:
    """Get the MCP server configuration for any agent."""
    return {
        "name": "locapb",
        "transport": "stdio",
        "command": locapb_bin,
        "args": ["serve"],
        "description": "Local code graph + memory + skills server for AI coding agents",
        "tools": [
            "locapb_analyze", "locapb_plan", "locapb_execute_step",
            "locapb_status", "locapb_suggest",
            "locapb_feedback", "locapb_remember", "locapb_forget",
            "locapb_graph_search", "locapb_graph_impact", "locapb_graph_risk",
            "locapb_graph_flows", "locapb_graph_flow_detail", "locapb_graph_community",
            "locapb_graph_tests", "locapb_graph_architecture", "locapb_graph_diff",
            "locapb_memory_search", "locapb_memory_decisions", "locapb_memory_facts",
            "locapb_memory_history", "locapb_memory_patterns", "locapb_memory_entities",
            "locapb_skill_read", "locapb_skill_list", "locapb_skill_search",
            "locapb_build", "locapb_update", "locapb_snapshot", "locapb_config",
        ],
        "system_instruction": (
            "RULE: Call locapb_analyze FIRST before reading files or writing code. "
            "This provides code graph context, relevant decisions, conventions, and patterns."
        ),
    }


def print_config(locapb_bin: str = "locapb") -> str:
    """Return formatted config JSON for manual setup."""
    config = get_mcp_config(locapb_bin)
    return json.dumps(config, indent=2)
