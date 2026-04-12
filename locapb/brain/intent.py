"""Rule-based intent classification. No LLM needed for Phase 1."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from locapb.graph.store import GraphStore


@dataclass
class Intent:
    """Classified intent from a user's task description."""

    task_type: str  # bug_fix | feature | refactor | question | debug | migration | architecture | general
    targets: list[str] = field(default_factory=list)  # qualified_names
    action: str = "unknown"  # fix | add | remove | change | understand | investigate
    scope: str = "unknown"  # single_function | module | cross_cutting | architecture
    target_communities: list[int] = field(default_factory=list)
    confidence: float = 0.5
    keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "task_type": self.task_type,
            "targets": self.targets[:5],
            "action": self.action,
            "scope": self.scope,
            "confidence": round(self.confidence, 2),
        }

    def decision_categories(self) -> list[str]:
        """Map intent to relevant decision categories for L1 memory scoping."""
        mapping = {
            "bug_fix": ["convention", "architecture"],
            "feature": ["architecture", "convention", "tool"],
            "refactor": ["architecture", "convention"],
            "migration": ["architecture", "tool"],
            "architecture": ["architecture"],
            "question": None,  # Load all
            "debug": ["convention", "tool"],
            "general": None,
        }
        return mapping.get(self.task_type)


# --- Task Type Classification ---

TASK_TYPE_PATTERNS = [
    ("bug_fix", [r"\bfix(?:ed|ing|es)?\b", r"\bbug\b", r"\berror\b", r"\bissue\b", r"\bbroken\b",
                 r"\bcrash(?:ed|ing|es)?\b", r"\bfail(?:ed|ing|s)?\b", r"\bwrong\b", r"\bincorrect\b",
                 r"\bnull\b", r"\bcheck\b"]),
    ("feature", [r"\badd(?:ed|ing|s)?\b", r"\bcreate[ds]?\b", r"\bimplement(?:ed|ing|s)?\b", r"\bbuild\b",
                 r"\bnew\b", r"\bintroduce\b", r"\bsupport\b"]),
    ("refactor", [r"\brefactor\b", r"\bclean\b", r"\brestructure\b", r"\breorganize\b",
                  r"\bsimplify\b", r"\bextract\b", r"\bmove\b"]),
    ("migration", [r"\bmigrate\b", r"\bupgrade\b", r"\bconvert\b", r"\bswitch\b",
                   r"\breplace\b"]),
    ("question", [r"\bhow\b", r"\bwhat\b", r"\bwhere\b", r"\bwhy\b",
                  r"\bexplain\b", r"\bunderstand\b", r"\bdescribe\b"]),
    ("debug", [r"\bdebug\b", r"\btrace\b", r"\binvestigate\b", r"\blog\b",
               r"\bprofile\b"]),
    ("architecture", [r"\barchitect\b", r"\bdesign\b", r"\bstructure\b",
                      r"\bpattern\b", r"\bmodularize\b"]),
]

ACTION_PATTERNS = [
    ("fix", [r"\bfix\b", r"\brepair\b", r"\bresolve\b", r"\bpatch\b"]),
    ("add", [r"\badd\b", r"\bcreate\b", r"\bimplement\b", r"\bbuild\b", r"\bnew\b"]),
    ("remove", [r"\bremove\b", r"\bdelete\b", r"\bdrop\b"]),
    ("change", [r"\bchange\b", r"\bmodify\b", r"\bupdate\b", r"\balter\b"]),
    ("understand", [r"\bexplain\b", r"\bunderstand\b", r"\bhow\b", r"\bwhat\b"]),
    ("investigate", [r"\bdebug\b", r"\btrace\b", r"\binvestigate\b", r"\bfind\b"]),
]


def _extract_code_terms(task: str) -> list[str]:
    """Extract potential code entity names from the task text."""
    terms = []
    # CamelCase words
    terms.extend(re.findall(r"\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b", task))
    # snake_case words
    terms.extend(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", task))
    # Quoted strings
    terms.extend(re.findall(r"[`'\"](\w+)[`'\"]", task))
    # File paths
    terms.extend(re.findall(r"\b[\w/]+\.(?:py|ts|js|tsx|jsx)\b", task))
    return [t for t in terms if len(t) > 2]


def classify_intent(task: str, files_hint: list[str] | None, graph: GraphStore) -> Intent:
    """Classify the user's task into an Intent. Rule-based, no LLM."""
    task_lower = task.lower()

    # Step 1: Classify task type
    task_type = "general"
    best_score = 0
    for ttype, patterns in TASK_TYPE_PATTERNS:
        score = sum(1 for p in patterns if re.search(p, task_lower))
        if score > best_score:
            best_score = score
            task_type = ttype

    # Step 2: Classify action
    action = "unknown"
    for act, patterns in ACTION_PATTERNS:
        if any(re.search(p, task_lower) for p in patterns):
            action = act
            break

    # Step 3: Find target nodes
    # First: extract explicit code terms (CamelCase, snake_case, quoted, file paths)
    code_terms = _extract_code_terms(task)
    candidates = []
    for term in code_terms:
        nodes = graph.search_nodes(term, limit=3)
        candidates.extend(nodes)

    # Second: if no code terms found, search graph with meaningful words from the task
    # This catches "fix resolver scoring" → finds resolver.py functions
    if not candidates:
        stop_words = {"the", "a", "an", "is", "in", "on", "to", "for", "of", "and", "or",
                      "fix", "add", "create", "implement", "how", "what", "why", "where",
                      "bug", "error", "issue", "new", "update", "change", "remove", "delete"}
        meaningful = [w for w in task_lower.split() if w not in stop_words and len(w) > 2]
        for word in meaningful[:5]:
            nodes = graph.search_nodes(word, limit=3)
            candidates.extend(nodes)

    if files_hint:
        for f in files_hint:
            file_nodes = graph.get_nodes_by_file(f)
            candidates.extend(file_nodes)

    # Deduplicate
    seen = set()
    targets = []
    for n in candidates:
        if n.qualified_name not in seen:
            seen.add(n.qualified_name)
            targets.append(n.qualified_name)

    # Step 4: Determine scope
    if len(targets) == 0:
        scope = "architecture"
    elif len(targets) == 1:
        node = graph.get_node(targets[0])
        scope = "single_function" if node and node.kind == "Function" else "module"
    else:
        communities = set()
        for t in targets:
            node = graph.get_node(t)
            if node and node.community_id is not None:
                communities.add(node.community_id)
        scope = "module" if len(communities) <= 2 else "cross_cutting"

    # Step 5: Get community IDs
    target_communities = []
    for t in targets:
        node = graph.get_node(t)
        if node and node.community_id is not None:
            target_communities.append(node.community_id)
    target_communities = list(set(target_communities))

    # Step 6: Confidence
    confidence = min(1.0, 0.3 + (best_score * 0.2) + (len(targets) * 0.1))

    # Step 7: Keywords
    keywords = [w for w in task_lower.split() if len(w) > 2 and w.isalpha()]

    return Intent(
        task_type=task_type,
        targets=targets[:10],
        action=action,
        scope=scope,
        target_communities=target_communities,
        confidence=confidence,
        keywords=keywords[:15],
    )
