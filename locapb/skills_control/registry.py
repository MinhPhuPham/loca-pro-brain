"""Skills registry — manages installed skills per workspace.

A skill is a self-contained folder:
  skill-name/
    SKILL.md          — main instruction file (YAML frontmatter + markdown)
    references/       — topic-specific knowledge files (loaded on demand)
    scripts/          — optional helper scripts
    assets/           — optional templates/data

Skills come from:
  - GitHub repos (git clone --depth 1)
  - Local directories (symlink or copy)
  - claude-skills catalog (pre-indexed)

Each workspace has its own installed skills in ~/.locapb/workspaces/<hash>/user-skills/
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

REGISTRY_FILE = "skills-registry.json"


@dataclass
class InstalledSkill:
    """A skill installed in a workspace."""

    name: str
    source: str  # "github:owner/repo/path" | "local:/path" | "catalog:name"
    language: str | None = None  # "swiftui" | "kotlin" | "python" | None
    tags: list[str] = field(default_factory=list)
    path: str = ""  # absolute path to skill directory
    version: str = ""
    description: str = ""
    has_references: bool = False
    reference_count: int = 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "source": self.source,
            "language": self.language,
            "tags": self.tags,
            "path": self.path,
            "version": self.version,
            "description": self.description,
            "has_references": self.has_references,
            "reference_count": self.reference_count,
        }

    @classmethod
    def from_dict(cls, d: dict) -> InstalledSkill:
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


class SkillsRegistry:
    """Manages installed skills for a workspace."""

    def __init__(self, workspace_dir: Path):
        self.workspace_dir = workspace_dir
        self.skills_dir = workspace_dir / "user-skills"
        self.registry_path = workspace_dir / REGISTRY_FILE
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self._skills: dict[str, InstalledSkill] = {}
        self._load()

    def _load(self) -> None:
        """Load registry from disk."""
        if self.registry_path.exists():
            try:
                data = json.loads(self.registry_path.read_text())
                for entry in data.get("skills", []):
                    skill = InstalledSkill.from_dict(entry)
                    self._skills[skill.name] = skill
            except (json.JSONDecodeError, TypeError):
                logger.warning("Corrupt registry file, starting fresh")

    def _save(self) -> None:
        """Save registry to disk."""
        data = {
            "version": "1.0.0",
            "skills": [s.to_dict() for s in self._skills.values()],
        }
        self.registry_path.write_text(json.dumps(data, indent=2))

    # --- Install ---

    def install_from_github(
        self,
        repo: str,
        skill_path: str | None = None,
        language: str | None = None,
        tags: list[str] | None = None,
    ) -> InstalledSkill:
        """Install a skill from a GitHub repo.

        Args:
            repo: "owner/repo" or "owner/repo/subdir"
            skill_path: path within repo to the skill directory (if not root)
            language: e.g. "swiftui", "kotlin", "python"
            tags: additional tags for matching

        Examples:
            install_from_github("AvdLee/SwiftUI-Agent-Skill/swiftui-expert-skill", language="swiftui")
            install_from_github("alirezarezvani/claude-skills/engineering-team/code-reviewer")
        """
        # Parse repo string
        parts = repo.split("/")
        if len(parts) < 2:
            raise ValueError(f"Invalid repo: {repo}. Expected owner/repo or owner/repo/path")

        owner_repo = f"{parts[0]}/{parts[1]}"
        sub_path = "/".join(parts[2:]) if len(parts) > 2 else ""
        if skill_path:
            sub_path = skill_path

        # Determine skill name
        skill_name = parts[-1] if sub_path else parts[1]

        # Clone repo (shallow)
        clone_dir = self.skills_dir / f"_repos" / owner_repo.replace("/", "_")
        clone_dir.parent.mkdir(parents=True, exist_ok=True)

        if not (clone_dir / ".git").exists():
            result = subprocess.run(
                ["git", "clone", "--depth", "1", f"https://github.com/{owner_repo}.git", str(clone_dir)],
                capture_output=True, text=True, timeout=60,
            )
            if result.returncode != 0:
                raise RuntimeError(f"git clone failed: {result.stderr}")
        else:
            # Pull latest
            subprocess.run(
                ["git", "pull", "--ff-only"],
                cwd=str(clone_dir), capture_output=True, text=True, timeout=30,
            )

        # Locate skill directory
        if sub_path:
            source_dir = clone_dir / sub_path
        else:
            source_dir = clone_dir

        if not source_dir.exists():
            raise FileNotFoundError(f"Skill path not found: {source_dir}")

        # Validate skill_name to prevent path traversal
        if "/" in skill_name or "\\" in skill_name or ".." in skill_name or "\x00" in skill_name:
            raise ValueError(f"Invalid skill name: {skill_name}")

        # Copy skill to workspace
        target_dir = self.skills_dir / skill_name
        # Ensure target stays inside skills_dir
        if not target_dir.resolve().is_relative_to(self.skills_dir.resolve()):
            raise ValueError(f"Skill path escapes skills directory: {skill_name}")
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(source_dir, target_dir)

        # Parse SKILL.md for metadata
        skill = self._scan_skill_dir(skill_name, target_dir)
        skill.source = f"github:{repo}"
        skill.language = language
        skill.tags = tags or []

        self._skills[skill_name] = skill
        self._save()

        logger.info("Installed skill: %s from %s", skill_name, repo)
        return skill

    def install_from_local(
        self,
        source_path: Path,
        name: str | None = None,
        language: str | None = None,
        tags: list[str] | None = None,
    ) -> InstalledSkill:
        """Install a skill from a local directory (copies it)."""
        source_path = Path(source_path).resolve()
        if not source_path.exists():
            raise FileNotFoundError(f"Source not found: {source_path}")

        skill_name = name or source_path.name
        target_dir = self.skills_dir / skill_name

        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(source_path, target_dir)

        skill = self._scan_skill_dir(skill_name, target_dir)
        skill.source = f"local:{source_path}"
        skill.language = language
        skill.tags = tags or []

        self._skills[skill_name] = skill
        self._save()

        return skill

    # --- Uninstall ---

    def uninstall(self, name: str) -> bool:
        """Remove a skill."""
        if name not in self._skills:
            return False

        skill_dir = self.skills_dir / name
        if skill_dir.exists():
            shutil.rmtree(skill_dir)

        del self._skills[name]
        self._save()
        return True

    # --- Query ---

    def list_skills(self, language: str | None = None) -> list[InstalledSkill]:
        """List installed skills, optionally filtered by language."""
        skills = list(self._skills.values())
        if language:
            skills = [s for s in skills if s.language and s.language.lower() == language.lower()]
        return skills

    def get_skill(self, name: str) -> InstalledSkill | None:
        return self._skills.get(name)

    def get_skill_content(self, name: str) -> str | None:
        """Read the SKILL.md content for an installed skill."""
        skill = self._skills.get(name)
        if not skill:
            return None
        skill_md = Path(skill.path) / "SKILL.md"
        if skill_md.exists():
            return skill_md.read_text()
        return None

    def get_reference(self, skill_name: str, ref_name: str) -> str | None:
        """Read a specific reference file from a skill."""
        skill = self._skills.get(skill_name)
        if not skill:
            return None
        refs_dir = Path(skill.path) / "references"
        ref_path = refs_dir / ref_name
        if not ref_path.suffix:
            ref_path = ref_path.with_suffix(".md")
        # Prevent path traversal via ref_name (e.g. "../../etc/passwd")
        if not ref_path.resolve().is_relative_to(refs_dir.resolve()):
            return None
        if ref_path.exists():
            return ref_path.read_text()
        return None

    def list_references(self, skill_name: str) -> list[str]:
        """List available reference files for a skill."""
        skill = self._skills.get(skill_name)
        if not skill:
            return []
        refs_dir = Path(skill.path) / "references"
        if not refs_dir.exists():
            return []
        return sorted(f.stem for f in refs_dir.iterdir() if f.suffix == ".md")

    def search_skills(self, query: str) -> list[InstalledSkill]:
        """Search skills by name, language, tags, or description."""
        query_lower = query.lower()
        results = []
        for skill in self._skills.values():
            score = 0
            if query_lower in skill.name.lower():
                score += 10
            if skill.language and query_lower in skill.language.lower():
                score += 8
            if any(query_lower in t.lower() for t in skill.tags):
                score += 5
            if query_lower in skill.description.lower():
                score += 3
            if score > 0:
                results.append((score, skill))
        results.sort(key=lambda x: -x[0])
        return [s for _, s in results]

    # --- Update ---

    def update_skill(self, name: str) -> InstalledSkill | None:
        """Update a skill from its source (git pull for GitHub sources)."""
        skill = self._skills.get(name)
        if not skill:
            return None

        if skill.source.startswith("github:"):
            repo = skill.source.removeprefix("github:")
            return self.install_from_github(
                repo, language=skill.language, tags=skill.tags,
            )
        return skill

    def update_all(self) -> list[str]:
        """Update all skills from GitHub sources."""
        updated = []
        for name, skill in list(self._skills.items()):
            if skill.source.startswith("github:"):
                try:
                    self.update_skill(name)
                    updated.append(name)
                except Exception as e:
                    logger.warning("Failed to update %s: %s", name, e)
        return updated

    # --- Internal ---

    def _scan_skill_dir(self, name: str, skill_dir: Path) -> InstalledSkill:
        """Scan a skill directory and extract metadata."""
        skill_md = skill_dir / "SKILL.md"
        description = ""
        version = ""

        if skill_md.exists():
            content = skill_md.read_text(errors="replace")
            # Parse YAML frontmatter
            import re
            match = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
            if match:
                for line in match.group(1).split("\n"):
                    if ":" in line and not line.strip().startswith("#"):
                        key, _, val = line.partition(":")
                        key = key.strip().strip('"')
                        val = val.strip().strip('"').strip("'")
                        if key == "description":
                            description = val
                        elif key == "version":
                            version = val

        refs_dir = skill_dir / "references"
        ref_count = len(list(refs_dir.glob("*.md"))) if refs_dir.exists() else 0

        return InstalledSkill(
            name=name,
            source="",
            path=str(skill_dir),
            description=description,
            version=version,
            has_references=ref_count > 0,
            reference_count=ref_count,
        )
