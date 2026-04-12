"""Wing/Room/Hall hierarchy for memory — the MemPalace pattern.

Every memory item gets hierarchical metadata for scoped retrieval:
  Wing  → namespace:  "workspace" | "project_<slug>" | "person_<name>"
  Hall  → type:       "decisions" | "facts" | "patterns" | "history" | "errors"
  Room  → topic slug: "auth-migration" | "payments" | "error-handling"

Benchmark evidence: +34pp recall when filtering by wing+room before vector search.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone


# --- Room Inference ---

ROOM_KEYWORDS: dict[str, list[str]] = {
    "auth": ["auth", "login", "session", "token", "permission", "oauth", "jwt", "password"],
    "payments": ["payment", "charge", "refund", "billing", "stripe", "invoice", "subscription"],
    "database": ["database", "sql", "migration", "schema", "query", "table", "index", "prisma"],
    "api": ["api", "endpoint", "route", "handler", "request", "response", "rest", "graphql"],
    "testing": ["test", "mock", "fixture", "assert", "coverage", "jest", "pytest", "spec"],
    "deploy": ["deploy", "ci", "cd", "pipeline", "docker", "kubernetes", "staging", "production"],
    "error-handling": ["error", "exception", "catch", "throw", "retry", "fallback", "crash"],
    "performance": ["performance", "cache", "optimize", "slow", "latency", "memory", "profil"],
    "security": ["security", "encrypt", "secret", "vulnerability", "sanitize", "xss", "csrf"],
    "frontend": ["ui", "component", "react", "css", "layout", "render", "state", "hook"],
    "config": ["config", "environment", "setting", "env", "toml", "yaml", "dotenv"],
}


def infer_room(text: str) -> str:
    """Infer the room (topic slug) from text content."""
    text_lower = text.lower()
    scores: dict[str, int] = {}

    for room, keywords in ROOM_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text_lower)
        if score > 0:
            scores[room] = score

    if scores:
        return max(scores, key=scores.get)
    return "general"


def infer_room_from_intent(intent) -> str:
    """Infer room from an Intent object."""
    # Use targets to determine room
    if intent.targets:
        target_text = " ".join(intent.targets)
        room = infer_room(target_text)
        if room != "general":
            return room

    # Use keywords
    if intent.keywords:
        room = infer_room(" ".join(intent.keywords))
        if room != "general":
            return room

    # Fall back to task type mapping
    task_room_map = {
        "bug_fix": "error-handling",
        "feature": "general",
        "refactor": "general",
        "migration": "database",
        "debug": "error-handling",
        "question": "general",
    }
    return task_room_map.get(intent.task_type, "general")


def classify_wing(source: str | None = None, entity_name: str | None = None) -> str:
    """Classify the wing (namespace) for a memory item.

    Args:
        source: Origin of the memory item (for future per-source namespacing).
        entity_name: If set, scopes to a person-specific wing.
    """
    if entity_name:
        return f"person_{entity_name.lower()}"
    return "workspace"


def classify_hall(item_type: str) -> str:
    """Classify the hall (category) for a memory item."""
    hall_map = {
        "decision": "decisions",
        "fact": "facts",
        "pattern": "patterns",
        "prompt": "history",
        "error": "errors",
        "entity": "facts",
    }
    return hall_map.get(item_type, "history")


# --- Importance Scoring ---

def compute_importance(
    item_type: str,
    confidence: float = 1.0,
    category: str | None = None,
) -> float:
    """Compute importance score (0-1) for a memory item.

    Used in L1 scoring: importance * 0.7 + recency * 0.3
    """
    base_importance = {
        "decision": 0.8,
        "fact": 0.5,
        "pattern": 0.6,
        "entity": 0.4,
        "prompt": 0.3,
    }.get(item_type, 0.5)

    # Boost for architectural decisions
    if category == "architecture":
        base_importance = min(1.0, base_importance + 0.15)
    elif category == "convention":
        base_importance = min(1.0, base_importance + 0.1)

    # Scale by confidence
    return round(base_importance * confidence, 2)


def recency_factor(timestamp_str: str) -> float:
    """Compute recency factor: 1 / (1 + days_since).

    Recent items score ~1.0, old items decay toward 0.
    """
    try:
        ts = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        days = max(0, (now - ts).days)
        return 1.0 / (1.0 + float(days))
    except (ValueError, TypeError):
        return 0.5


def importance_recency_score(importance: float, timestamp_str: str) -> float:
    """Combined score: importance * 0.7 + recency * 0.3 (MemPalace pattern)."""
    recency = recency_factor(timestamp_str)
    return importance * 0.7 + recency * 0.3


# --- Duplicate Detection ---

def compute_freshness(timestamp: str | None = None) -> str:
    """Compute freshness badge from a timestamp (llm-wiki pattern).

    Always computed dynamically against current time — never cached at insert.
    Green (≤14 days), Yellow (≤60 days), Red (>60 days), Unknown.
    """
    if not timestamp:
        return "green"  # New item = fresh
    try:
        ts = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        days = (now - ts).days
        if days <= 14:
            return "green"
        elif days <= 60:
            return "yellow"
        else:
            return "red"
    except (ValueError, TypeError):
        return "unknown"


def check_duplicate(
    content: str,
    wing: str,
    room: str,
    vectors,
    threshold: float = 0.9,
) -> bool:
    """Check if near-identical content already exists in the same wing/room.

    Returns True if duplicate found (skip storing).
    """
    existing = vectors.search(
        query=content,
        filters={"wing": wing, "room": room},
        top_k=1,
    )
    if existing and existing[0].score >= threshold:
        return True
    return False
