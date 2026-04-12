"""Rule-based extraction of decisions, entities, and facts from prompt text + tool output.

No LLM required. Uses regex patterns and keyword matching.
Confidence scoring ensures only high-quality extractions are stored (>= 0.7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# --- Decision Extraction ---

DECISION_SIGNALS: list[tuple[str, float]] = [
    (r"\b(?:decided?|choosing?|chose|opted?|selected?|agreed?)\b.*?\b(?:to|for|on|that)\b", 0.9),
    (r"\b(?:always|never|must|shall)\b.*?\b(?:use|follow|avoid|keep|be|have)\b", 0.85),
    (r"\b(?:convention|rule|pattern|standard)\b.*?\b(?:is|should be|will be)\b", 0.8),
    (r"\bfrom now on\b", 0.9),
    (r"\bgoing forward\b", 0.85),
    (r"\blet'?s?\s+(?:use|go with|stick with|switch to)\b", 0.85),
    (r"\bwe(?:'re| are)\s+(?:using|going with|switching to)\b", 0.8),
    (r"\bprefer\s+\w+\s+over\b", 0.8),
    (r"\bdon'?t\s+(?:use|do|add|import)\b", 0.75),
    # Broader patterns for implicit decisions
    (r"\b\w+\s+(?:are|is)\s+always\b", 0.75),
    (r"\b(?:uses?|runs?|deploys?)\s+\w+\s+(?:for|via|through)\b", 0.7),
    (r"\b\w+\s+owns?\s+(?:the\s+)?\w+", 0.7),
]

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "architecture": ["module", "service", "layer", "microservice", "monolith", "database",
                      "cache", "queue", "event", "api", "gateway", "schema", "model"],
    "convention": ["naming", "pattern", "style", "format", "convention", "standard",
                    "rule", "case", "prefix", "suffix", "indent"],
    "tool": ["library", "framework", "tool", "package", "dependency", "plugin",
             "sdk", "cli", "version", "install"],
    "process": ["deploy", "review", "test", "ci", "workflow", "pipeline", "merge",
                "branch", "release", "staging"],
}


@dataclass
class ExtractedDecision:
    topic: str
    category: str
    decision: str
    rationale: str | None
    confidence: float


@dataclass
class ExtractedEntity:
    name: str
    kind: str  # person | service | tool | project | other
    properties: dict | None = None


@dataclass
class ExtractedFact:
    subject: str
    predicate: str
    object: str
    confidence: float = 0.8


@dataclass
class ExtractionResult:
    decisions: list[ExtractedDecision] = field(default_factory=list)
    entities: list[ExtractedEntity] = field(default_factory=list)
    facts: list[ExtractedFact] = field(default_factory=list)
    outcome: str = "pending"  # success | partial | failed | pending


def _extract_sentence(text: str, match_start: int) -> str:
    """Extract the sentence containing the match position."""
    # Find sentence boundaries
    start = text.rfind(".", 0, match_start)
    start = start + 1 if start >= 0 else 0
    end = text.find(".", match_start)
    end = end + 1 if end >= 0 else len(text)

    sentence = text[start:end].strip()
    # Cap at reasonable length
    if len(sentence) > 200:
        sentence = sentence[:200]
    return sentence


def _extract_topic(sentence: str) -> str:
    """Extract the topic/subject from a decision sentence."""
    # Try to find a quoted term
    quoted = re.findall(r'[`"\'](\w[\w\s.-]+)[`"\']', sentence)
    if quoted:
        return quoted[0].strip().lower()[:50]

    # Try to find "use X" or "switch to X"
    use_match = re.search(r"\b(?:use|switch to|go with|prefer)\s+(\w[\w.-]+)", sentence, re.IGNORECASE)
    if use_match:
        return use_match.group(1).lower()[:50]

    # Try to find "for X" pattern
    for_match = re.search(r"\bfor\s+(\w[\w\s.-]+?)(?:\s+(?:we|I|use|always|never)|\.|$)", sentence, re.IGNORECASE)
    if for_match:
        return for_match.group(1).strip().lower()[:50]

    # Fallback: first meaningful noun phrase
    words = [w for w in sentence.split() if len(w) > 3 and w[0].islower()]
    return words[0] if words else "general"


def _classify_category(sentence: str) -> str:
    """Classify decision into category based on keywords."""
    lower = sentence.lower()
    scores: dict[str, int] = {}
    for cat, keywords in CATEGORY_KEYWORDS.items():
        scores[cat] = sum(1 for kw in keywords if kw in lower)

    if scores:
        best = max(scores, key=scores.get)
        if scores[best] > 0:
            return best
    return "general"


def extract_decisions(user_input: str, tool_outputs: list[dict] | None = None) -> list[ExtractedDecision]:
    """Extract decisions from prompt text and tool outputs. Rule-based, no LLM."""
    results: list[ExtractedDecision] = []
    seen: set[str] = set()

    # Combine all text sources
    texts = [user_input]
    if tool_outputs:
        for t in tool_outputs:
            content = t.get("content", "") or t.get("text", "")
            if isinstance(content, str):
                texts.append(content)

    all_text = "\n".join(texts)

    for pattern, base_confidence in DECISION_SIGNALS:
        for match in re.finditer(pattern, all_text, re.IGNORECASE):
            sentence = _extract_sentence(all_text, match.start())
            if len(sentence) < 10:
                continue

            # Skip duplicates (O(1) set lookup instead of O(n) linear scan)
            if sentence in seen:
                continue
            seen.add(sentence)

            topic = _extract_topic(sentence)
            category = _classify_category(sentence)

            if base_confidence >= 0.7:
                results.append(ExtractedDecision(
                    topic=topic,
                    category=category,
                    decision=sentence,
                    rationale=None,
                    confidence=base_confidence,
                ))

    return results


# --- Entity Extraction ---

ENTITY_PATTERNS: list[tuple[str, str]] = [
    # "Alice owns auth" → person
    (r"\b([A-Z][a-z]+)\s+(?:owns|manages|maintains|leads|works on)\b", "person"),
    # "@username" → person
    (r"@(\w{2,20})\b", "person"),
    # "deploy to AWS/GCP/Azure" → service
    (r"\b(?:deploy(?:ed|ing)?\s+to|hosted on|running on)\s+([A-Z][\w.-]+)", "service"),
    # "using Stripe/Redis/PostgreSQL" → service
    (r"\b(?:using|via|through|with)\s+([A-Z][\w.-]+)\b", "service"),
    # "install package-name" → tool
    (r"\b(?:install|add|use)\s+([a-z][\w.-]+)\b", "tool"),
]


def extract_entities(user_input: str, tool_outputs: list[dict] | None = None) -> list[ExtractedEntity]:
    """Extract entities (people, services, tools) from text."""
    results: list[ExtractedEntity] = []
    seen: set[str] = set()

    texts = [user_input]
    if tool_outputs:
        for t in tool_outputs:
            content = t.get("content", "") or t.get("text", "")
            if isinstance(content, str):
                texts.append(content)

    all_text = "\n".join(texts)

    # Common false positives to skip
    skip_names = {
        "The", "This", "That", "It", "We", "They", "You", "I",
        "If", "When", "How", "What", "Where", "Why", "But", "And",
        "Error", "Warning", "Note", "TODO", "FIXME", "None", "True", "False",
    }

    for pattern, kind in ENTITY_PATTERNS:
        for match in re.finditer(pattern, all_text):
            name = match.group(1).strip()
            if name in skip_names or name in seen or len(name) < 2:
                continue
            seen.add(name)
            results.append(ExtractedEntity(name=name, kind=kind))

    return results


# --- Fact Extraction ---

FACT_PATTERNS: list[tuple[str, str]] = [
    # "X uses Y" → (X, uses, Y)
    (r"(\b[A-Z]\w+)\s+(?:now\s+)?(uses|runs|deploys to|connects to|depends on|calls|imports)\s+(?:the\s+)?(\w[\w\s.-]+)", "relation"),
    # "X is Y" → (X, is, Y)
    (r"(\b[A-Z]\w+)\s+(is|are)\s+(?:a |the |an )?(\w[\w\s.-]+)", "identity"),
    # "X owns Y" → (X, owns, Y)
    (r"(\b[A-Z]\w+)\s+(?:now\s+)?(owns|manages|maintains|responsible for)\s+(?:the\s+)?(\w[\w\s.-]+)", "ownership"),
]


def extract_facts(user_input: str, tool_outputs: list[dict] | None = None) -> list[ExtractedFact]:
    """Extract subject-predicate-object facts from text."""
    results: list[ExtractedFact] = []
    seen: set[str] = set()

    texts = [user_input]
    if tool_outputs:
        for t in tool_outputs:
            content = t.get("content", "") or t.get("text", "")
            if isinstance(content, str):
                texts.append(content)

    all_text = "\n".join(texts)

    for pattern, fact_type in FACT_PATTERNS:
        for match in re.finditer(pattern, all_text, re.IGNORECASE):
            subject = match.group(1).strip()[:50]
            predicate = match.group(2).strip().lower()
            obj = match.group(3).strip()[:50]

            # Skip trivial facts
            if len(subject) < 2 or len(obj) < 2:
                continue

            key = f"{subject}|{predicate}|{obj}"
            if key in seen:
                continue
            seen.add(key)

            results.append(ExtractedFact(
                subject=subject,
                predicate=predicate,
                object=obj,
                confidence=0.7 if fact_type == "identity" else 0.8,
            ))

    return results


# --- Outcome Detection ---

SUCCESS_SIGNALS = [
    r"\b(?:success|succeeded|passed|works|working|fixed|done|completed|resolved)\b",
    r"\b(?:lgtm|ship it|merged|approved)\b",
    r"exit code[:\s]*0\b",
]

FAILURE_SIGNALS = [
    r"\b(?:fail|failed|error|crash|broken|bug|wrong|incorrect)\b",
    r"\b(?:traceback|exception|panic|fatal)\b",
    r"exit code[:\s]*[1-9]\d*\b",
]


def detect_outcome(tool_outputs: list[dict] | None = None) -> str:
    """Detect task outcome from tool outputs."""
    if not tool_outputs:
        return "pending"

    all_text = "\n".join(
        str(t.get("content", "") or t.get("text", ""))
        for t in tool_outputs
    ).lower()

    success_count = sum(1 for p in SUCCESS_SIGNALS if re.search(p, all_text, re.IGNORECASE))
    failure_count = sum(1 for p in FAILURE_SIGNALS if re.search(p, all_text, re.IGNORECASE))

    if failure_count > success_count:
        return "failed"
    if success_count > 0:
        return "success"
    if failure_count > 0:
        return "partial"
    return "pending"


def extract_all(
    user_input: str,
    tool_outputs: list[dict] | None = None,
) -> ExtractionResult:
    """Run all extractors and return combined result."""
    return ExtractionResult(
        decisions=extract_decisions(user_input, tool_outputs),
        entities=extract_entities(user_input, tool_outputs),
        facts=extract_facts(user_input, tool_outputs),
        outcome=detect_outcome(tool_outputs),
    )
