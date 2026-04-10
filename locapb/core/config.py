"""Configuration loader for locapb. Supports global + workspace-level TOML config."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


DEFAULT_GLOBAL_DIR = Path.home() / ".locapb"

DEFAULT_CONFIG: dict[str, Any] = {
    "languages": ["python", "typescript", "javascript"],
    "max_file_size_kb": 500,
    "ignore_patterns": [
        "node_modules",
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "coverage",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "*.min.js",
        "*.min.css",
        "*.map",
        "*.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
    ],
    "graph": {
        "max_depth": 2,
        "max_nodes_per_query": 200,
        "risk_weights": {
            "callers": 0.25,
            "test_coverage": 0.25,
            "security": 0.15,
            "flows": 0.15,
            "community_crossing": 0.20,
        },
    },
    "memory": {
        "l1_max_decisions": 10,
        "l2_top_k": 5,
        "l2_min_effectiveness": 0.5,
        "pattern_reinforce_delta": 0.1,
        "pattern_weaken_delta": -0.15,
        "pattern_archive_threshold": 0.2,
        "pattern_archive_min_uses": 5,
        "regen_prompt_interval": 5,
        "decision_confidence_threshold": 0.7,
    },
    "skills": {
        "token_budget": 500,
        "architecture_max_tokens": 800,
        "conventions_max_tokens": 300,
        "module_max_tokens": 400,
        "workflows_max_tokens": 400,
    },
    "providers": {
        "local": {"enabled": True, "model": "llama3.2:3b", "url": "http://localhost:11434"},
        "openrouter": {"enabled": False, "model": "anthropic/claude-3-haiku", "api_key_env": "OPENROUTER_API_KEY"},
    },
    "server": {
        "transport": "stdio",
    },
}


@dataclass
class Config:
    """Merged configuration from global + workspace TOML files."""

    global_dir: Path = field(default_factory=lambda: DEFAULT_GLOBAL_DIR)
    workspace_dir: Path | None = None
    data: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_CONFIG))

    def get(self, dotpath: str, default: Any = None) -> Any:
        """Get a config value by dot-separated path. e.g. 'graph.max_depth'"""
        parts = dotpath.split(".")
        val: Any = self.data
        for part in parts:
            if isinstance(val, dict):
                val = val.get(part)
                if val is None:
                    return default
            else:
                return default
        return val

    @property
    def workspaces_dir(self) -> Path:
        return self.global_dir / "workspaces"

    @property
    def ignore_patterns(self) -> list[str]:
        return self.data.get("ignore_patterns", DEFAULT_CONFIG["ignore_patterns"])

    @property
    def languages(self) -> list[str]:
        return self.data.get("languages", DEFAULT_CONFIG["languages"])

    @property
    def max_file_size_kb(self) -> int:
        return self.data.get("max_file_size_kb", DEFAULT_CONFIG["max_file_size_kb"])


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base. Override wins for scalar values."""
    result = dict(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


def load_config(global_dir: Path | None = None, workspace_path: Path | None = None) -> Config:
    """Load config from global + workspace TOML files, merged over defaults."""
    gdir = global_dir or DEFAULT_GLOBAL_DIR
    data = dict(DEFAULT_CONFIG)

    # Load global config
    global_config_path = gdir / "config.toml"
    if global_config_path.exists():
        with open(global_config_path, "rb") as f:
            global_data = tomllib.load(f)
        data = _deep_merge(data, global_data)

    # Load workspace config
    ws_dir: Path | None = None
    if workspace_path:
        from locapb.core.workspace import get_workspace_dir

        ws_dir = get_workspace_dir(gdir, workspace_path)
        ws_config_path = ws_dir / "config.toml"
        if ws_config_path.exists():
            with open(ws_config_path, "rb") as f:
                ws_data = tomllib.load(f)
            data = _deep_merge(data, ws_data)

    return Config(global_dir=gdir, workspace_dir=ws_dir, data=data)
