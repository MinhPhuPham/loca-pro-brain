"""Workspace detection and management. Maps git repos to workspace directories."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path


def find_git_root(path: Path) -> Path | None:
    """Find the git root directory for the given path."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(path),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return Path(result.stdout.strip())
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def workspace_hash(repo_path: Path) -> str:
    """Generate a stable hash for a workspace from its absolute path."""
    return hashlib.sha256(str(repo_path.resolve()).encode()).hexdigest()[:16]


def get_workspace_dir(global_dir: Path, repo_path: Path) -> Path:
    """Get the workspace storage directory for a given repo."""
    whash = workspace_hash(repo_path)
    return global_dir / "workspaces" / whash


def get_workspace_name(repo_path: Path) -> str:
    """Get a human-readable workspace name from the repo path.

    Includes parent directory to reduce collisions (e.g. two repos both named "api").
    """
    parts = repo_path.resolve().parts
    if len(parts) >= 2:
        return f"{parts[-2]}/{parts[-1]}"
    return repo_path.name


class Workspace:
    """Represents a locapb workspace backed by a git repository."""

    def __init__(self, repo_path: Path, global_dir: Path):
        self.repo_path = repo_path.resolve()
        self.global_dir = global_dir
        self.workspace_dir = get_workspace_dir(global_dir, self.repo_path)
        self.name = get_workspace_name(self.repo_path)
        self.hash = workspace_hash(self.repo_path)

    @property
    def graph_db_path(self) -> Path:
        return self.workspace_dir / "graph.db"

    @property
    def memory_db_path(self) -> Path:
        return self.workspace_dir / "memory.db"

    @property
    def vectors_dir(self) -> Path:
        return self.workspace_dir / "vectors"

    @property
    def cache_dir(self) -> Path:
        return self.workspace_dir / "cache"

    @property
    def skills_dir(self) -> Path:
        return self.workspace_dir / "skills"

    @property
    def identity_path(self) -> Path:
        return self.workspace_dir / "identity.md"

    @property
    def snapshots_dir(self) -> Path:
        return self.workspace_dir / "snapshots"

    @property
    def config_path(self) -> Path:
        return self.workspace_dir / "config.toml"

    def ensure_dirs(self) -> None:
        """Create all workspace directories if they don't exist."""
        for d in [
            self.workspace_dir,
            self.vectors_dir,
            self.cache_dir,
            self.skills_dir,
            self.skills_dir / "modules",
            self.skills_dir / "entities",
            self.skills_dir / "plans",
            self.snapshots_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)

    def init_identity(self, stack: str = "", team: str = "") -> None:
        """Create the identity.md file (L0 memory)."""
        content = f"# {self.name}\n"
        if stack:
            content += f"Stack: {stack}\n"
        if team:
            content += f"Team: {team}\n"
        content += f"Repo: {self.repo_path}\n"
        self.identity_path.write_text(content)

    def is_initialized(self) -> bool:
        """Check if this workspace has been initialized."""
        return self.workspace_dir.exists() and self.identity_path.exists()

    def get_git_head(self) -> str | None:
        """Get current HEAD commit hash."""
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        return None

    def get_changed_files(self, since: str = "HEAD~1") -> list[str]:
        """Get files changed since a given commit."""
        try:
            result = subprocess.run(
                ["git", "diff", "--name-only", since],
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                return [f for f in result.stdout.strip().split("\n") if f]
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        return []

    @classmethod
    def detect(cls, path: Path | None = None, global_dir: Path | None = None) -> Workspace | None:
        """Auto-detect workspace from current directory or given path."""
        from locapb.core.config import DEFAULT_GLOBAL_DIR

        search_path = path or Path.cwd()
        gdir = global_dir or DEFAULT_GLOBAL_DIR

        git_root = find_git_root(search_path)
        if git_root:
            return cls(git_root, gdir)

        # Fallback: use the directory itself (non-git projects)
        return cls(search_path, gdir)
