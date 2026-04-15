"""Path validation and security utilities."""

from __future__ import annotations

from pathlib import Path


def validate_path(path: str | Path, base_dir: str | Path) -> Path:
    """Validate that a path is within the base directory. Prevents path traversal."""
    resolved = Path(path).resolve()
    base = Path(base_dir).resolve()
    if not str(resolved).startswith(str(base)):
        raise ValueError(f"Path traversal detected: {path} is outside {base_dir}")
    return resolved


def is_safe_filename(name: str) -> bool:
    """Check that a filename doesn't contain dangerous characters."""
    dangerous = {".", "..", "/", "\\", "\x00"}
    parts = name.split("/")
    return all(p not in dangerous and "\x00" not in p for p in parts)


import re

_FTS5_SPECIAL = re.compile(r'[*^"(){}[\]:;!@#$%&|<>~`]')


def sanitize_fts_query(query: str) -> str:
    """Sanitize user input for FTS5 search. Strips special operators."""
    # Remove FTS5 operators and special characters
    clean = _FTS5_SPECIAL.sub(" ", query)
    # Remove FTS5 keywords
    words = [w for w in clean.split() if w.upper() not in ("AND", "OR", "NOT", "NEAR")]
    return " ".join(words)


def sanitize_git_ref(ref: str) -> str:
    """Sanitize git ref to prevent command injection. Only allows safe characters."""
    # Git refs: alphanumeric, -, _, ., /, ~, ^, @
    clean = re.sub(r"[^a-zA-Z0-9\-_./~^@]", "", ref)
    # Prevent path traversal
    if ".." in clean and "/" in clean:
        clean = clean.replace("..", "")
    return clean or "HEAD"
