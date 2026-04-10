"""Skills catalog: clone/sync from claude-skills repo, index locally, match by keyword/LLM.

Flow:
1. `locapb skills sync` — git clone/pull the repo once into ~/.locapb/skills-repo/
2. `locapb skills index` — scan local SKILL.md files, build JSON index
3. `locapb skills suggest` — match repo profile against local index
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

REPO_URL = "https://github.com/alirezarezvani/claude-skills.git"
SKILL_DOMAINS = [
    "engineering-team",
    "engineering",
    "marketing-skill",
    "c-level-advisor",
    "product-team",
    "project-management",
    "ra-qm-team",
    "business-growth",
    "finance",
]


@dataclass
class SkillEntry:
    """A single skill from the catalog."""

    name: str
    description: str
    domain: str
    path: str  # e.g. "engineering-team/code-reviewer"
    keywords: list[str] = field(default_factory=list)
    category: str | None = None
    frameworks: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    has_scripts: bool = False
    has_references: bool = False
    local_path: str | None = None  # absolute path to SKILL.md on disk

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "path": self.path,
            "keywords": self.keywords,
            "category": self.category,
            "frameworks": self.frameworks,
            "languages": self.languages,
            "has_scripts": self.has_scripts,
            "has_references": self.has_references,
            "local_path": self.local_path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SkillEntry:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def get_skills_repo_dir() -> Path:
    """Get the local path where the claude-skills repo is stored."""
    from locapb.core.config import DEFAULT_GLOBAL_DIR
    return DEFAULT_GLOBAL_DIR / "skills-repo"


def get_default_catalog_path() -> Path:
    """Get the default catalog index file path."""
    from locapb.core.config import DEFAULT_GLOBAL_DIR
    return DEFAULT_GLOBAL_DIR / "catalog" / "claude_skills.json"


def sync_skills_repo(repo_dir: Path | None = None) -> dict:
    """Clone or pull the claude-skills repo into the local directory.

    Returns: {"action": "cloned"|"updated"|"unchanged", "path": str}
    """
    repo_dir = repo_dir or get_skills_repo_dir()
    repo_dir.parent.mkdir(parents=True, exist_ok=True)

    if (repo_dir / ".git").exists():
        # Pull latest
        try:
            result = subprocess.run(
                ["git", "pull", "--ff-only"],
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                if "Already up to date" in result.stdout:
                    return {"action": "unchanged", "path": str(repo_dir)}
                return {"action": "updated", "path": str(repo_dir)}
            else:
                logger.warning("git pull failed: %s", result.stderr)
                return {"action": "unchanged", "path": str(repo_dir), "error": result.stderr}
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            return {"action": "unchanged", "path": str(repo_dir), "error": str(e)}
    else:
        # Clone
        try:
            result = subprocess.run(
                ["git", "clone", "--depth", "1", REPO_URL, str(repo_dir)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return {"action": "cloned", "path": str(repo_dir)}
            else:
                raise RuntimeError(f"git clone failed: {result.stderr}")
        except subprocess.TimeoutExpired:
            raise RuntimeError("git clone timed out")


def index_skills_from_disk(repo_dir: Path | None = None) -> list[SkillEntry]:
    """Scan the local clone of claude-skills and build the catalog index.

    Reads SKILL.md frontmatter from each skill directory.
    """
    repo_dir = repo_dir or get_skills_repo_dir()
    if not repo_dir.exists():
        raise RuntimeError(f"Skills repo not found at {repo_dir}. Run `locapb skills sync` first.")

    skills: list[SkillEntry] = []

    for domain in SKILL_DOMAINS:
        domain_dir = repo_dir / domain
        if not domain_dir.exists():
            continue

        for skill_dir in sorted(domain_dir.iterdir()):
            if not skill_dir.is_dir():
                continue

            skill_md = skill_dir / "SKILL.md"
            if not skill_md.exists():
                continue

            try:
                content = skill_md.read_text(errors="replace")
                fm = _parse_frontmatter(content)

                name = fm.get("name", skill_dir.name)
                description = fm.get("description", "")

                skill = SkillEntry(
                    name=name,
                    description=description,
                    domain=domain,
                    path=f"{domain}/{skill_dir.name}",
                    keywords=_extract_keywords(name, description, domain),
                    category=fm.get("category", domain),
                    has_scripts=(skill_dir / "scripts").is_dir(),
                    has_references=(skill_dir / "references").is_dir(),
                    local_path=str(skill_md),
                )
                skills.append(skill)

            except Exception as e:
                logger.warning("Failed to index %s/%s: %s", domain, skill_dir.name, e)

    return skills


def save_catalog(skills: list[SkillEntry], output_path: Path | None = None) -> Path:
    """Save the skill catalog index to a JSON file."""
    output_path = output_path or get_default_catalog_path()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": "1.0.0",
        "source": REPO_URL,
        "total_skills": len(skills),
        "domains": list(SKILL_DOMAINS),
        "skills": [s.to_dict() for s in skills],
    }
    output_path.write_text(json.dumps(data, indent=2))
    return output_path


def load_catalog(catalog_path: Path | None = None) -> list[SkillEntry]:
    """Load a previously saved skill catalog index."""
    catalog_path = catalog_path or get_default_catalog_path()
    if not catalog_path.exists():
        return []
    data = json.loads(catalog_path.read_text())
    return [SkillEntry.from_dict(s) for s in data.get("skills", [])]


def read_skill_content(skill: SkillEntry) -> str | None:
    """Read the full SKILL.md content for a skill entry."""
    if skill.local_path:
        path = Path(skill.local_path)
        if path.exists():
            return path.read_text(errors="replace")
    return None


def _parse_frontmatter(content: str) -> dict[str, Any]:
    """Parse YAML frontmatter from SKILL.md content."""
    match = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
    if not match:
        return {}

    frontmatter: dict[str, Any] = {}
    for line in match.group(1).split("\n"):
        line = line.strip()
        if ":" in line and not line.startswith("#") and not line.startswith("-"):
            key, _, value = line.partition(":")
            key = key.strip().strip('"')
            value = value.strip().strip('"').strip("'")
            if key and value:
                frontmatter[key] = value

    return frontmatter


def _extract_keywords(name: str, description: str, domain: str) -> list[str]:
    """Extract search keywords from skill name and description."""
    stop_words = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "can", "shall", "this", "that", "these",
        "those", "it", "its", "you", "your", "we", "our", "they", "their",
        "and", "or", "but", "not", "no", "so", "if", "then", "else", "when",
        "how", "what", "which", "who", "whom", "where", "why", "from", "to",
        "in", "on", "at", "by", "for", "with", "about", "of", "as", "into",
        "through", "during", "before", "after", "above", "below", "use",
        "using", "used", "uses", "skill", "agent", "claude", "code",
    }

    text = f"{name} {description} {domain}".lower()
    words = re.findall(r"[a-z][a-z0-9]+", text)
    keywords = [w for w in words if w not in stop_words and len(w) > 2]
    seen: set[str] = set()
    result = []
    for kw in keywords:
        if kw not in seen:
            seen.add(kw)
            result.append(kw)
    return result[:20]
