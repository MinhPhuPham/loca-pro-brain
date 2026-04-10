"""4-layer memory retrieval stack. The core of contextScopeItemMention."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locapb.memory.store import MemoryStore
from locapb.memory.vectors import VectorBackend


@dataclass
class MemoryContext:
    """Assembled memory context from the 4-layer stack."""

    l0: str  # Identity (~50 tokens)
    l1: str  # Active decisions (~200 tokens)
    l2: str  # Task-relevant recall (~300 tokens)
    l3: str | None = None  # Deep search (on-demand)

    def format(self) -> str:
        """Format all loaded layers into a single string."""
        sections = [self.l0, self.l1]
        if self.l2:
            sections.append(self.l2)
        if self.l3:
            sections.append(self.l3)
        return "\n\n".join(s for s in sections if s.strip())

    def stats(self) -> dict[str, int]:
        from locapb.core.tokens import estimate_tokens

        return {
            "l0_tokens": estimate_tokens(self.l0),
            "l1_tokens": estimate_tokens(self.l1),
            "l2_tokens": estimate_tokens(self.l2),
            "total_tokens": estimate_tokens(self.format()),
        }


class MemoryStack:
    """4-layer memory retrieval stack implementing contextScopeItemMention.

    L0: Workspace Identity (~50 tokens) — ALWAYS loaded
    L1: Active Decisions (~200 tokens) — ALWAYS loaded, filtered by intent category
    L2: Task-Relevant Recall (~300 tokens) — Per-prompt, semantic search + patterns
    L3: Deep Search (unlimited) — On-demand via locapb_memory_search tool
    """

    def __init__(self, memory: MemoryStore, vectors: VectorBackend, workspace_path: Path):
        self.memory = memory
        self.vectors = vectors
        self.identity_path = workspace_path / "identity.md"

    def get_l0(self) -> str:
        """L0: Workspace Identity (~50 tokens). ALWAYS loaded.

        Source: identity.md file created on `locapb init`.
        """
        if self.identity_path.exists():
            content = self.identity_path.read_text()
            return content[:200]  # Hard cap: 200 chars ~50 tokens
        return ""

    def get_l1(self, categories: list[str] | None = None, limit: int = 10) -> str:
        """L1: Active Decisions (~200 tokens). ALWAYS loaded.

        Scoped by intent-derived categories when available.
        """
        decisions = self.memory.get_active_decisions(categories=categories, limit=limit)
        if not decisions:
            return ""

        lines = ["## Active Decisions"]
        for d in decisions:
            lines.append(f"- [{d.category}] {d.decision} ({d.timestamp[:10]})")
        return "\n".join(lines)

    def get_l2(
        self,
        keywords: list[str] | None = None,
        target_communities: list[int] | None = None,
        task_type: str | None = None,
        targets: list[str] | None = None,
    ) -> str:
        """L2: Task-Relevant Recall (~300 tokens). Loaded per-prompt based on intent.

        Combines: semantic search results + relevant patterns + recent history.
        """
        sections: list[str] = []

        # Semantic search on intent keywords
        if keywords:
            query = " ".join(keywords)
            filters: dict[str, Any] = {"status": "active"}
            if target_communities:
                filters["community"] = target_communities

            search_results = self.vectors.search(query=query, filters=filters, top_k=5)
            if search_results:
                sections.append("## Relevant Context")
                for r in search_results:
                    sections.append(f"- {r.document}")

        # Patterns for this task type
        if task_type:
            patterns = self.memory.get_patterns(
                task_type=task_type,
                min_effectiveness=0.5,
                limit=3,
            )
            if patterns:
                sections.append("## Patterns That Work")
                for p in patterns:
                    sections.append(
                        f"- {p.pattern} (effectiveness: {p.effectiveness:.1f}, used {p.hit_count}x)"
                    )

        # Recent prompts about the same targets
        if targets:
            recent = self.memory.get_recent_prompts_about(targets=targets, limit=3)
            if recent:
                sections.append("## Recent History")
                for r in recent:
                    sections.append(
                        f"- {r.timestamp[:10]}: {r.user_input[:80]}... -> {r.outcome}"
                    )

        return "\n".join(sections)

    def get_l3(self, query: str) -> str:
        """L3: Deep Search (on-demand). Called only via locapb_memory_search tool.

        Full semantic search without community scoping.
        """
        results = self.vectors.search(query=query, top_k=10)
        fts_results = self.memory.search_fts(query, limit=10)

        sections = ["## Deep Search Results"]

        # Vector results
        seen_ids: set[str] = set()
        for r in results:
            sections.append(f"- [{r.metadata.get('type', '?')}] {r.document}")
            seen_ids.add(r.id)

        # FTS results (deduplicated)
        for r in fts_results:
            fts_id = f"{r['type']}_{r['id']}"
            if fts_id not in seen_ids:
                sections.append(f"- [{r['type']}] {r['text']}")

        return "\n".join(sections)

    def gather(
        self,
        categories: list[str] | None = None,
        keywords: list[str] | None = None,
        target_communities: list[int] | None = None,
        task_type: str | None = None,
        targets: list[str] | None = None,
    ) -> MemoryContext:
        """Gather full memory context (L0 + L1 + L2)."""
        return MemoryContext(
            l0=self.get_l0(),
            l1=self.get_l1(categories=categories),
            l2=self.get_l2(
                keywords=keywords,
                target_communities=target_communities,
                task_type=task_type,
                targets=targets,
            ),
        )
