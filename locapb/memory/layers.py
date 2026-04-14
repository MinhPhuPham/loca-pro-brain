"""4-layer memory retrieval stack. The core of contextScopeItemMention."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locapb.memory.store import MemoryStore
from locapb.memory.vectors import VectorBackend

MEMORY_PROTOCOL = """## Memory Protocol
1. ALWAYS call locapb_analyze first — it loads L0+L1+L2 automatically
2. BEFORE guessing about past decisions: call locapb_memory_search
3. WHEN facts change: use locapb_remember (auto-invalidates old facts)
4. AFTER task completion: locapb_feedback reports outcome — patterns learn
5. FOR historical context: locapb_memory_facts with subject query"""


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

    def __init__(self, memory: MemoryStore, vectors: VectorBackend, workspace_path: Path, graph=None):
        self.memory = memory
        self.vectors = vectors
        self.identity_path = workspace_path / "identity.md"
        self._graph = graph  # Optional: enables graph-expanded L2 search

    def get_l0(self) -> str:
        """L0: Workspace Identity + Memory Protocol (~80 tokens). ALWAYS loaded.

        Source: identity.md + MEMORY_PROTOCOL (teaches LLM how to use memory tools).
        """
        parts = []
        if self.identity_path.exists():
            parts.append(self.identity_path.read_text()[:200])
        parts.append(MEMORY_PROTOCOL)
        return "\n\n".join(parts)

    # F2: MemPalace §2.1 — hard cap to prevent L1 token blowout
    MAX_L1_ITEMS = 15
    MAX_L1_CHARS = 3200  # ~800 tokens

    def get_l1(self, categories: list[str] | None = None, limit: int = 15) -> str:
        """L1: Active Decisions (~200 tokens). ALWAYS loaded.

        Scoring: importance * 0.7 + recency * 0.3 (MemPalace pattern).
        Scoped by intent-derived categories when available.
        Hard-capped at MAX_L1_ITEMS (15) and MAX_L1_CHARS (3200) per MemPalace §2.1.
        """
        from locapb.memory.hierarchy import importance_recency_score

        # Over-fetch, then rank by importance+recency
        decisions = self.memory.get_active_decisions(categories=categories, limit=limit * 3)
        if not decisions:
            return ""

        # Sort by importance * 0.7 + recency * 0.3
        scored = sorted(
            decisions,
            key=lambda d: importance_recency_score(d.importance, d.timestamp),
            reverse=True,
        )
        top = scored[:min(limit, self.MAX_L1_ITEMS)]

        lines = ["## Active Decisions"]
        for d in top:
            lines.append(f"- [{d.category}] {d.decision} ({d.timestamp[:10]})")

        result = "\n".join(lines)
        # Hard cap at MAX_L1_CHARS to stay within ~800 token budget
        if len(result) > self.MAX_L1_CHARS:
            result = result[:self.MAX_L1_CHARS].rsplit("\n", 1)[0]
        return result

    def get_l2(
        self,
        keywords: list[str] | None = None,
        target_communities: list[int] | None = None,
        task_type: str | None = None,
        targets: list[str] | None = None,
        wing: str = "workspace",
        room: str | None = None,
    ) -> str:
        """L2: Task-Relevant Recall (~300 tokens). Loaded per-prompt based on intent.

        Combines: semantic search results + relevant patterns + recent history.
        Graph-expanded: uses callees of target functions to expand search keywords.
        """
        sections: list[str] = []

        # Graph expansion: add callee names to keywords (mempalace bridge pattern)
        if self._graph and targets and keywords:
            expanded = set(keywords)
            for target in targets[:3]:
                callees = self._graph.get_callees(target)
                for callee in callees[:5]:
                    expanded.add(callee.name.lower())
            keywords = list(expanded)

        # Semantic search on intent keywords with hierarchical filtering
        if keywords:
            query = " ".join(keywords)
            filters: dict[str, Any] = {"status": "active"}
            if wing:
                filters["wing"] = wing
            if room:
                filters["room"] = room
            if target_communities:
                filters["community"] = target_communities

            search_results = self.vectors.search(query=query, filters=filters, top_k=5)

            # Fallback: if room-scoped search returns nothing, try without room filter
            if not search_results and room:
                broader_filters = {"status": "active"}
                if wing:
                    broader_filters["wing"] = wing
                search_results = self.vectors.search(query=query, filters=broader_filters, top_k=5)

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

        Uses Reciprocal Rank Fusion (RRF) to merge FTS5 + vector results
        into a single ranked list (CRG pattern). k=60 is standard.
        """
        vec_results = self.vectors.search(query=query, top_k=10)
        fts_results = self.memory.search_fts(query, limit=10)

        # RRF: score(doc) = sum(1/(k + rank_i)) for each source
        k = 60
        rrf_scores: dict[str, float] = {}
        rrf_docs: dict[str, str] = {}
        rrf_types: dict[str, str] = {}

        for rank, r in enumerate(vec_results):
            rrf_scores[r.id] = rrf_scores.get(r.id, 0) + 1.0 / (k + rank)
            rrf_docs[r.id] = r.document
            rrf_types[r.id] = r.metadata.get("type", "?")

        for rank, r in enumerate(fts_results):
            fts_id = f"{r['type']}_{r['id']}"
            rrf_scores[fts_id] = rrf_scores.get(fts_id, 0) + 1.0 / (k + rank)
            rrf_docs[fts_id] = r["text"]
            rrf_types[fts_id] = r["type"]

        # Sort by RRF score descending
        ranked = sorted(rrf_scores.items(), key=lambda x: -x[1])

        sections = ["## Deep Search Results"]
        seen_text: set[str] = set()
        for doc_id, score in ranked[:15]:
            text = rrf_docs.get(doc_id, "")
            if text in seen_text:
                continue
            seen_text.add(text)
            dtype = rrf_types.get(doc_id, "?")
            sections.append(f"- [{dtype}] {text}")

        return "\n".join(sections)

    def gather(
        self,
        categories: list[str] | None = None,
        keywords: list[str] | None = None,
        target_communities: list[int] | None = None,
        task_type: str | None = None,
        targets: list[str] | None = None,
        wing: str = "workspace",
        room: str | None = None,
    ) -> MemoryContext:
        """Gather full memory context (L0 + L1 + L2).

        Wing/Room used for L2 hierarchical filtering (MemPalace pattern, +34pp recall).
        """
        return MemoryContext(
            l0=self.get_l0(),
            l1=self.get_l1(categories=categories),
            l2=self.get_l2(
                keywords=keywords,
                target_communities=target_communities,
                task_type=task_type,
                targets=targets,
                wing=wing,
                room=room,
            ),
        )
