"""Token-budgeted skill file selection based on intent scope."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from locapb.brain.intent import Intent
from locapb.core.tokens import estimate_tokens, truncate_to_tokens


@dataclass
class SkillFile:
    """A loaded skill file with its content."""

    path: str
    content: str
    tokens: int


def select_skills(
    intent: Intent,
    skills_dir: Path,
    token_budget: int = 500,
) -> list[SkillFile]:
    """Select relevant skill files for this prompt, within token budget.

    contextScopeItemMention: only load what's relevant to the intent scope.
    """
    skills: list[SkillFile] = []
    remaining = token_budget

    # ALWAYS: CONVENTIONS.md (200 tokens max) — highest ROI
    conventions = _load_skill(skills_dir / "CONVENTIONS.md", max_tokens=min(200, remaining))
    if conventions:
        skills.append(conventions)
        remaining -= conventions.tokens

    if remaining <= 0:
        return skills

    # SCOPED: target community module doc (300 tokens max)
    if intent.target_communities:
        # Try to find a matching module doc
        modules_dir = skills_dir / "modules"
        if modules_dir.exists():
            for md_file in modules_dir.iterdir():
                if md_file.suffix == ".md":
                    mod = _load_skill(md_file, max_tokens=min(300, remaining))
                    if mod:
                        skills.append(mod)
                        remaining -= mod.tokens
                        break  # Only load primary community

    if remaining <= 0:
        return skills

    # TASK-TYPE: workflow section (100 tokens)
    if intent.task_type in ("bug_fix", "debug"):
        # Load error patterns
        errors = _load_skill(skills_dir / "ERROR-PATTERNS.md", max_tokens=min(100, remaining))
        if errors:
            skills.append(errors)
            remaining -= errors.tokens

    if remaining <= 0:
        return skills

    # ARCHITECTURE: only if cross-cutting scope (remaining budget)
    if intent.scope in ("cross_cutting", "architecture") and remaining > 200:
        arch = _load_skill(skills_dir / "ARCHITECTURE.md", max_tokens=remaining)
        if arch:
            skills.append(arch)
            remaining -= arch.tokens

    # TEST-MAP: if task involves writing tests
    if remaining > 50 and intent.action == "add" and "test" in " ".join(intent.keywords):
        testmap = _load_skill(skills_dir / "TEST-MAP.md", max_tokens=min(100, remaining))
        if testmap:
            skills.append(testmap)
            remaining -= testmap.tokens

    # RISK-ZONES: for refactors and migrations
    if remaining > 50 and intent.task_type in ("refactor", "migration"):
        risks = _load_skill(skills_dir / "RISK-ZONES.md", max_tokens=min(100, remaining))
        if risks:
            skills.append(risks)
            remaining -= risks.tokens

    return skills


def _load_skill(path: Path, max_tokens: int) -> SkillFile | None:
    """Load and truncate a skill file."""
    if not path.exists():
        return None
    content = path.read_text()
    if not content.strip():
        return None
    truncated = truncate_to_tokens(content, max_tokens)
    tokens = estimate_tokens(truncated)
    return SkillFile(path=path.name, content=truncated, tokens=tokens)
