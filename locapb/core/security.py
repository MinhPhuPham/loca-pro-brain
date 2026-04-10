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
