"""Claude Code hook installer. Configures PreToolUse/PostToolUse/Stop hooks in settings.json."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

HOOK_SCRIPT_NAME = "locapb-hook.cjs"


def get_hooks_dir() -> Path:
    """Get the Claude Code hooks directory."""
    return Path.home() / ".claude" / "hooks" / "locapb"


def get_settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def install_hooks(locapb_bin: str = "locapb") -> dict:
    """Install locapb hooks into Claude Code settings.json.

    Sets up:
    - PreToolUse: inject graph/memory context before tool calls
    - PostToolUse (Bash): trigger learning loop after git mutations
    - Stop: flush pending memory writes
    """
    hooks_dir = get_hooks_dir()
    hooks_dir.mkdir(parents=True, exist_ok=True)

    # Copy hook script
    hook_src = Path(__file__).parent / HOOK_SCRIPT_NAME
    hook_dst = hooks_dir / HOOK_SCRIPT_NAME
    if hook_src.exists():
        shutil.copy2(hook_src, hook_dst)
    else:
        # Generate it inline
        _write_hook_script(hook_dst, locapb_bin)

    # Update settings.json
    settings_path = get_settings_path()
    settings: dict = {}
    if settings_path.exists():
        settings = json.loads(settings_path.read_text())

    hooks = settings.setdefault("hooks", {})

    # PreToolUse — context injection
    pre_tool = hooks.setdefault("PreToolUse", [])
    locapb_pre = {
        "matcher": "Grep|Glob|Bash|Read|Edit|Write",
        "hooks": [{
            "type": "command",
            "command": f"node \"{hook_dst}\"",
            "timeout": 8,
            "statusMessage": "locapb: enriching context...",
        }],
    }
    # Add if not already present
    if not any("locapb" in json.dumps(h) for h in pre_tool):
        pre_tool.append(locapb_pre)

    # PostToolUse — learning loop
    post_tool = hooks.setdefault("PostToolUse", [])
    locapb_post = {
        "matcher": "Bash",
        "hooks": [{
            "type": "command",
            "command": f"node \"{hook_dst}\"",
            "timeout": 5,
            "statusMessage": "locapb: learning...",
        }],
    }
    if not any("locapb" in json.dumps(h) for h in post_tool):
        post_tool.append(locapb_post)

    # Stop — flush memory
    stop_hooks = hooks.setdefault("Stop", [])
    locapb_stop = {
        "matcher": "",
        "hooks": [{
            "type": "command",
            "command": f"node \"{hook_dst}\"",
            "timeout": 3,
        }],
    }
    if not any("locapb" in json.dumps(h) for h in stop_hooks):
        stop_hooks.append(locapb_stop)

    settings_path.write_text(json.dumps(settings, indent=2))

    return {
        "hook_script": str(hook_dst),
        "settings_updated": str(settings_path),
        "events": ["PreToolUse", "PostToolUse", "Stop"],
    }


def install_mcp(locapb_bin: str = "locapb") -> dict:
    """Register locapb as an MCP server in Claude Code."""
    import subprocess

    try:
        result = subprocess.run(
            ["claude", "mcp", "add", "locapb", "--transport", "stdio", "--", locapb_bin, "serve"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return {"registered": True, "command": f"{locapb_bin} serve"}
        return {"registered": False, "error": result.stderr}
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return {"registered": False, "error": str(e)}


def _write_hook_script(path: Path, locapb_bin: str) -> None:
    """Generate the hook script (Node.js, following GitNexus pattern)."""
    script = f'''#!/usr/bin/env node
/**
 * locapb hook script for Claude Code.
 * Handles PreToolUse (context injection), PostToolUse (learning), Stop (flush).
 * Pattern: read JSON stdin → dispatch → spawnSync CLI → return additionalContext.
 */
const {{ spawnSync }} = require("child_process");
const fs = require("fs");

function readInput() {{
  try {{
    return JSON.parse(fs.readFileSync(0, "utf-8"));
  }} catch {{
    return {{}};
  }}
}}

const handlers = {{
  PreToolUse: (input) => {{
    const cwd = input.cwd || process.cwd();
    try {{
      const result = spawnSync("{locapb_bin}", [
        "hook-context", "--event", "pre",
        "--tool", input.tool_name || "",
        "--cwd", cwd,
      ], {{
        input: JSON.stringify(input.tool_input || {{}}),
        encoding: "utf-8",
        timeout: 7000,
        cwd,
      }});

      if (result.status === 0 && result.stdout && result.stdout.trim()) {{
        const response = JSON.parse(result.stdout);
        if (response.context) {{
          console.log(JSON.stringify({{
            hookSpecificOutput: {{
              hookEventName: "PreToolUse",
              additionalContext: response.context,
            }},
          }}));
        }}
      }}
    }} catch {{}}
  }},

  PostToolUse: (input) => {{
    const cwd = input.cwd || process.cwd();
    try {{
      // Fire-and-forget: trigger learning loop
      spawnSync("{locapb_bin}", [
        "hook-context", "--event", "post",
        "--tool", input.tool_name || "",
        "--cwd", cwd,
      ], {{
        input: JSON.stringify({{
          tool_input: input.tool_input || {{}},
          tool_output: input.tool_output || {{}},
        }}),
        encoding: "utf-8",
        timeout: 4000,
      }});
    }} catch {{}}
  }},

  Stop: (_input) => {{
    try {{
      spawnSync("{locapb_bin}", [
        "hook-context", "--event", "stop",
      ], {{
        encoding: "utf-8",
        timeout: 2000,
      }});
    }} catch {{}}
  }},
}};

function main() {{
  try {{
    const input = readInput();
    const handler = handlers[input.hook_event_name];
    if (handler) handler(input);
  }} catch {{}}
}}

main();
'''
    path.write_text(script)
    path.chmod(0o755)
