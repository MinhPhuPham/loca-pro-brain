"""Skills suggestion engine. Matches repo profile against claude-skills catalog.

Uses local LLM (Ollama) for semantic keyword matching when available,
falls back to TF-IDF/keyword scoring when no LLM is present.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locapb.catalog.fetcher import SkillEntry, load_catalog, get_default_catalog_path
from locapb.core.providers import LLMProvider

logger = logging.getLogger(__name__)


@dataclass
class RepoProfile:
    """Profile of the analyzed repository."""

    languages: dict[str, int] = field(default_factory=dict)
    frameworks: list[str] = field(default_factory=list)
    has_tests: bool = False
    test_framework: str | None = None
    has_ci: bool = False
    ci_platform: str | None = None
    has_docker: bool = False
    package_managers: list[str] = field(default_factory=list)
    project_type: str = "unknown"
    file_count: int = 0
    community_count: int = 0
    keywords: list[str] = field(default_factory=list)  # from graph analysis


@dataclass
class SkillMatch:
    """A suggested skill with match score and reasons."""

    skill: SkillEntry
    score: float
    reasons: list[str] = field(default_factory=list)
    install_command: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.skill.name,
            "domain": self.skill.domain,
            "description": self.skill.description[:200],
            "score": round(self.score, 3),
            "reasons": self.reasons,
            "install_command": self.install_command,
            "path": self.skill.path,
        }


def profile_repo(graph_store, workspace_path: Path) -> RepoProfile:
    """Build a RepoProfile from the code graph + filesystem signals."""
    profile = RepoProfile()

    # Languages from graph
    profile.languages = graph_store.get_language_distribution()

    # File count
    profile.file_count = graph_store.count_files()
    profile.community_count = graph_store.count_communities()

    # Tests from graph
    test_count = graph_store.count_nodes(kind="Test")
    profile.has_tests = test_count > 0

    # Frameworks from filesystem
    profile.frameworks = _detect_frameworks(workspace_path)

    # Test framework
    profile.test_framework = _detect_test_framework(workspace_path)

    # CI
    ci_paths = [
        (".github/workflows", "github_actions"),
        (".gitlab-ci.yml", "gitlab_ci"),
        ("Jenkinsfile", "jenkins"),
        (".circleci", "circleci"),
    ]
    for path, platform in ci_paths:
        if (workspace_path / path).exists():
            profile.has_ci = True
            profile.ci_platform = platform
            break

    # Docker
    profile.has_docker = (
        (workspace_path / "Dockerfile").exists()
        or (workspace_path / "docker-compose.yml").exists()
        or (workspace_path / "docker-compose.yaml").exists()
    )

    # Package managers
    pm_checks = [
        ("pyproject.toml", "pip"), ("setup.py", "pip"), ("requirements.txt", "pip"),
        ("package.json", "npm"), ("pnpm-lock.yaml", "pnpm"),
        ("yarn.lock", "yarn"), ("Cargo.toml", "cargo"), ("go.mod", "go"),
    ]
    for filename, pm in pm_checks:
        if (workspace_path / filename).exists():
            profile.package_managers.append(pm)

    # Project type
    profile.project_type = _classify_project_type(workspace_path, profile)

    # Keywords from top function/class names
    profile.keywords = _extract_repo_keywords(graph_store)

    return profile


def _detect_frameworks(workspace_path: Path) -> list[str]:
    """Detect frameworks from config files and imports."""
    frameworks = []
    checks = {
        "pyproject.toml": ["fastapi", "flask", "django", "sqlalchemy", "prisma", "pydantic"],
        "package.json": ["react", "next", "vue", "nuxt", "angular", "express", "nest", "svelte", "astro"],
        "requirements.txt": ["fastapi", "flask", "django", "celery", "pytorch", "tensorflow"],
    }
    for filename, fw_list in checks.items():
        config_path = workspace_path / filename
        if config_path.exists():
            try:
                content = config_path.read_text().lower()
                for fw in fw_list:
                    if fw in content:
                        frameworks.append(fw)
            except OSError:
                pass
    return list(set(frameworks))


def _detect_test_framework(workspace_path: Path) -> str | None:
    """Detect test framework from config."""
    if (workspace_path / "pytest.ini").exists() or (workspace_path / "conftest.py").exists():
        return "pytest"
    pkg = workspace_path / "package.json"
    if pkg.exists():
        try:
            data = json.loads(pkg.read_text())
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            if "jest" in deps:
                return "jest"
            if "vitest" in deps:
                return "vitest"
            if "mocha" in deps:
                return "mocha"
        except (json.JSONDecodeError, OSError):
            pass
    return None


def _classify_project_type(workspace_path: Path, profile: RepoProfile) -> str:
    """Classify project type from signals."""
    if any(fw in profile.frameworks for fw in ("react", "vue", "angular", "svelte", "next", "nuxt")):
        if any(fw in profile.frameworks for fw in ("fastapi", "flask", "django", "express", "nest")):
            return "fullstack"
        return "frontend"
    if any(fw in profile.frameworks for fw in ("fastapi", "flask", "django", "express", "nest")):
        return "api"
    if (workspace_path / "setup.py").exists() or (workspace_path / "setup.cfg").exists():
        return "library"
    if profile.has_docker and profile.file_count > 50:
        return "service"
    return "unknown"


def _extract_repo_keywords(graph_store) -> list[str]:
    """Extract meaningful keywords from top-level function/class names."""
    stop_words = {"init", "main", "test", "setup", "config", "utils", "helpers", "index"}
    keywords = []

    # Get top functions and classes
    for kind in ("Function", "Class"):
        rows = graph_store.conn.execute(
            "SELECT DISTINCT name FROM nodes WHERE kind = ? LIMIT 50", (kind,)
        ).fetchall()
        for r in rows:
            name = r["name"].lower()
            # Split camelCase and snake_case
            parts = re.findall(r"[a-z]+", re.sub(r"([A-Z])", r" \1", name).lower())
            for part in parts:
                if part not in stop_words and len(part) > 2:
                    keywords.append(part)

    # Count and return most common
    counter = Counter(keywords)
    return [word for word, _ in counter.most_common(30)]


# --- Matching Engine ---


def _keyword_score(skill: SkillEntry, profile: RepoProfile) -> tuple[float, list[str]]:
    """Score a skill against the repo profile using keyword overlap (TF-IDF-like)."""
    score = 0.0
    reasons: list[str] = []

    skill_text = f"{skill.name} {skill.description} {' '.join(skill.keywords)}".lower()

    # Language match (0.3 weight)
    for lang in profile.languages:
        if lang in skill_text:
            score += 0.3
            reasons.append(f"Language: {lang}")
            break

    # Framework match (0.25 weight)
    for fw in profile.frameworks:
        if fw in skill_text:
            score += 0.25
            reasons.append(f"Framework: {fw}")
            break

    # Keyword overlap from repo function/class names (0.25 weight)
    repo_kw_set = set(profile.keywords)
    skill_kw_set = set(skill.keywords)
    overlap = repo_kw_set & skill_kw_set
    if overlap and repo_kw_set:
        kw_score = len(overlap) / max(len(skill_kw_set), 1)
        score += 0.25 * min(kw_score * 2, 1.0)  # Boost small overlaps
        if overlap:
            reasons.append(f"Keywords: {', '.join(list(overlap)[:5])}")

    # Project type match (0.1 weight)
    type_mappings = {
        "api": ["api", "backend", "server", "endpoint", "rest"],
        "frontend": ["frontend", "ui", "component", "react", "css", "page"],
        "fullstack": ["fullstack", "web", "app"],
        "library": ["library", "package", "sdk", "module"],
        "service": ["service", "microservice", "docker", "deploy"],
    }
    if profile.project_type in type_mappings:
        for kw in type_mappings[profile.project_type]:
            if kw in skill_text:
                score += 0.1
                reasons.append(f"Project type: {profile.project_type}")
                break

    # Domain relevance (0.1 weight) — engineering skills get a small bonus for code projects
    if skill.domain in ("engineering-team", "engineering") and profile.file_count > 5:
        score += 0.05
    if skill.domain == "marketing-skill" and profile.project_type in ("api", "service", "library"):
        score -= 0.1  # Marketing skills less relevant for backend libs

    return score, reasons


async def suggest_skills_llm(
    profile: RepoProfile,
    catalog: list[SkillEntry],
    provider: LLMProvider,
    top_k: int = 10,
) -> list[SkillMatch]:
    """Use local LLM to find the best skills by semantic matching.

    Sends the repo profile + skill names/descriptions to the LLM,
    asks it to rank the most relevant ones.
    """
    # First, narrow down candidates with keyword scoring
    candidates = suggest_skills_keyword(profile, catalog, top_k=30)
    if not candidates:
        return []

    # Build prompt for LLM
    profile_summary = (
        f"Languages: {', '.join(profile.languages.keys())}\n"
        f"Frameworks: {', '.join(profile.frameworks)}\n"
        f"Project type: {profile.project_type}\n"
        f"Has tests: {profile.has_tests} ({profile.test_framework or 'unknown'})\n"
        f"Has CI: {profile.has_ci} ({profile.ci_platform or 'none'})\n"
        f"Has Docker: {profile.has_docker}\n"
        f"File count: {profile.file_count}\n"
        f"Key topics: {', '.join(profile.keywords[:15])}\n"
    )

    skill_list = "\n".join(
        f"  {i+1}. {m.skill.name} [{m.skill.domain}] — {m.skill.description[:120]}"
        for i, m in enumerate(candidates)
    )

    prompt = (
        f"Given this project profile:\n{profile_summary}\n"
        f"Rank these skills by relevance (most relevant first). "
        f"Return ONLY a JSON array of skill names, top {top_k}:\n\n"
        f"{skill_list}\n\n"
        f"Return ONLY valid JSON array like: [\"skill-name-1\", \"skill-name-2\", ...]"
    )

    response = await provider.generate(
        prompt=prompt,
        system="You are a developer tools expert. Rank skills by relevance to the project. Return only a JSON array of skill names.",
        max_tokens=300,
        temperature=0.1,
    )

    if response:
        try:
            # Parse LLM response
            text = response.text.strip()
            # Extract JSON array from response
            match = re.search(r"\[.*?\]", text, re.DOTALL)
            if match:
                ranked_names = json.loads(match.group())
                # Build result in LLM-ranked order
                candidate_map = {m.skill.name: m for m in candidates}
                results = []
                for i, name in enumerate(ranked_names[:top_k]):
                    if name in candidate_map:
                        m = candidate_map[name]
                        m.score = 1.0 - (i * 0.05)  # Decaying score by rank
                        m.reasons.insert(0, "LLM-ranked")
                        results.append(m)
                if results:
                    return results
        except (json.JSONDecodeError, ValueError) as e:
            logger.debug("Failed to parse LLM ranking: %s", e)

    # Fallback to keyword results
    return candidates[:top_k]


def suggest_skills_keyword(
    profile: RepoProfile,
    catalog: list[SkillEntry],
    installed: set[str] | None = None,
    top_k: int = 10,
) -> list[SkillMatch]:
    """Score skills using keyword/TF-IDF matching (no LLM needed)."""
    installed = installed or set()
    matches: list[SkillMatch] = []

    for skill in catalog:
        if skill.name in installed:
            continue

        score, reasons = _keyword_score(skill, profile)

        if score > 0.15:  # Minimum threshold
            matches.append(SkillMatch(
                skill=skill,
                score=score,
                reasons=reasons,
                install_command=f"npx agent-skills-cli add {skill.name}",
            ))

    matches.sort(key=lambda m: m.score, reverse=True)
    return matches[:top_k]


async def suggest_skills(
    profile: RepoProfile,
    catalog: list[SkillEntry],
    provider: LLMProvider | None = None,
    top_k: int = 10,
) -> list[SkillMatch]:
    """Main entry point: suggest skills using LLM when available, keyword fallback."""
    if provider:
        result = await suggest_skills_llm(profile, catalog, provider, top_k)
        if result:
            return result

    return suggest_skills_keyword(profile, catalog, top_k=top_k)
