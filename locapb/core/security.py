"""Path validation and security utilities."""

from __future__ import annotations

import re
from pathlib import Path


def validate_path(path: str | Path, base_dir: str | Path) -> Path:
    """Validate that a path is within the base directory. Prevents path traversal.

    Uses Path.is_relative_to() for safe containment checks instead of
    string prefix matching (which fails on paths like /base-evil/file).
    """
    resolved = Path(path).resolve()
    base = Path(base_dir).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"Path traversal detected: {path} is outside {base_dir}")
    # Reject symlinks that point outside the base directory
    if resolved.is_symlink():
        real = resolved.resolve(strict=True)
        if not real.is_relative_to(base):
            raise ValueError(f"Symlink target outside base: {path} -> {real}")
    return resolved


def is_safe_filename(name: str) -> bool:
    """Check that a filename doesn't contain path traversal or dangerous characters.

    Rejects: null bytes, '..' components, absolute paths, backslashes.
    """
    if not name or "\x00" in name:
        return False
    # Reject absolute paths
    if name.startswith("/") or name.startswith("\\"):
        return False
    # Check each component
    parts = re.split(r"[/\\]", name)
    for part in parts:
        if not part:
            continue
        if part == "..":
            return False
    return True


def sanitize_name(name: str) -> str:
    """Sanitize a user-provided name for use as a filename/directory component.

    Strips dangerous characters, clamps length, returns a safe slug.
    """
    # Remove null bytes and path separators
    cleaned = re.sub(r'[\x00/\\]', '', name)
    # Replace '..' sequences
    cleaned = cleaned.replace('..', '_')
    # Clamp length
    return cleaned[:255] if cleaned else "unnamed"
