"""Language configuration registry for Tree-sitter parsing."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LanguageConfig:
    """Configuration for parsing a specific language with Tree-sitter."""

    name: str
    extensions: list[str]
    tree_sitter_package: str  # e.g. "tree_sitter_python"

    # Tree-sitter query patterns for extracting nodes
    function_query: str = ""
    class_query: str = ""
    import_query: str = ""
    call_query: str = ""
    test_patterns: list[str] = field(default_factory=list)

    # Decorator/annotation patterns
    decorator_query: str = ""


LANGUAGE_REGISTRY: dict[str, LanguageConfig] = {}


def register_language(config: LanguageConfig) -> None:
    LANGUAGE_REGISTRY[config.name] = config
    for ext in config.extensions:
        LANGUAGE_REGISTRY[ext] = config


def get_language_for_file(file_path: str) -> LanguageConfig | None:
    """Get the language config for a file by extension."""
    for ext in sorted(LANGUAGE_REGISTRY.keys(), key=len, reverse=True):
        if ext.startswith(".") and file_path.endswith(ext):
            return LANGUAGE_REGISTRY[ext]
    return None


# Register languages on import
from locapb.graph.languages.python_lang import PYTHON_CONFIG  # noqa: E402
from locapb.graph.languages.typescript_lang import JAVASCRIPT_CONFIG, TYPESCRIPT_CONFIG  # noqa: E402

register_language(PYTHON_CONFIG)
register_language(TYPESCRIPT_CONFIG)
register_language(JAVASCRIPT_CONFIG)

# Optional languages (require extra tree-sitter grammars)
try:
    from locapb.graph.languages.go_lang import GO_CONFIG  # noqa: E402
    register_language(GO_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.rust_lang import RUST_CONFIG  # noqa: E402
    register_language(RUST_CONFIG)
except ImportError:
    pass

# F11: Phase 3 languages — v3 §15
try:
    from locapb.graph.languages.java_lang import JAVA_CONFIG  # noqa: E402
    register_language(JAVA_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.csharp_lang import CSHARP_CONFIG  # noqa: E402
    register_language(CSHARP_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.ruby_lang import RUBY_CONFIG  # noqa: E402
    register_language(RUBY_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.php_lang import PHP_CONFIG  # noqa: E402
    register_language(PHP_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.swift_lang import SWIFT_CONFIG  # noqa: E402
    register_language(SWIFT_CONFIG)
except ImportError:
    pass

try:
    from locapb.graph.languages.kotlin_lang import KOTLIN_CONFIG  # noqa: E402
    register_language(KOTLIN_CONFIG)
except ImportError:
    pass

