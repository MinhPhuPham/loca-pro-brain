"""Language configuration registry for Tree-sitter parsing.

Each language defines:
- extensions: which file extensions it handles
- tree_sitter_package: the grammar module to load
- AST node types: which node types map to functions, classes, imports, calls
- test_patterns: how to detect test files/functions
- call_resolver_hints: language-specific hints for cross-file resolution

The parser dispatches on file extension → LanguageConfig → generic extraction
using the node type lists. Language-specific logic (decorators, extensions,
view composition) is handled by optional handler functions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Any


@dataclass
class LanguageConfig:
    """Configuration for parsing a specific language with Tree-sitter."""

    name: str
    extensions: list[str]
    tree_sitter_package: str

    # AST node types that define functions (extracted as Function nodes)
    function_types: list[str] = field(default_factory=list)

    # AST node types that define classes/structs/interfaces/protocols
    class_types: list[str] = field(default_factory=list)

    # AST node types for imports
    import_types: list[str] = field(default_factory=list)

    # AST node types for function/method calls
    call_types: list[str] = field(default_factory=list)

    # AST node types that wrap definitions (e.g., decorated_definition in Python)
    wrapper_types: list[str] = field(default_factory=list)

    # Patterns to detect test files/functions
    test_patterns: list[str] = field(default_factory=list)

    # Language-specific patterns for the resolver
    # e.g., "self." prefix handling, extension function receivers
    self_prefixes: list[str] = field(default_factory=list)

    # Entry point detection patterns
    entry_patterns: list[str] = field(default_factory=list)

    # Framework decorators that indicate entry points
    entry_decorators: list[str] = field(default_factory=list)

    # Old fields kept for backward compatibility
    function_query: str = ""
    class_query: str = ""
    import_query: str = ""
    call_query: str = ""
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

# Phase 3 languages
for mod_name, config_name in [
    ("java_lang", "JAVA_CONFIG"), ("csharp_lang", "CSHARP_CONFIG"),
    ("ruby_lang", "RUBY_CONFIG"), ("php_lang", "PHP_CONFIG"),
    ("swift_lang", "SWIFT_CONFIG"), ("kotlin_lang", "KOTLIN_CONFIG"),
]:
    try:
        mod = __import__(f"locapb.graph.languages.{mod_name}", fromlist=[config_name])
        register_language(getattr(mod, config_name))
    except (ImportError, AttributeError):
        pass
