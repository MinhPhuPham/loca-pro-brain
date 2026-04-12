"""Ruby language configuration for Tree-sitter parsing.

Key Ruby patterns:
- method (instance) and singleton_method (class-level)
- class Foo < Bar for inheritance
- module Foo for mixins
- require/require_relative for imports
- blocks: do...end and { }
"""

from locapb.graph.languages import LanguageConfig

RUBY_CONFIG = LanguageConfig(
    name="ruby",
    extensions=[".rb", ".rake", ".gemspec"],
    tree_sitter_package="tree_sitter_ruby",

    function_types=["method", "singleton_method"],
    class_types=["class", "module"],
    import_types=[],  # Ruby imports via method calls (require), not AST node type
    call_types=["call"],
    wrapper_types=[],

    self_prefixes=["self."],
    test_patterns=["test_", "_test.rb", "_spec.rb", "describe", "it "],
    entry_patterns=["main", "run"],
    entry_decorators=[],

    function_query="""
        [
            (method name: (identifier) @func.name) @func.def
            (singleton_method name: (identifier) @func.name) @func.def
        ]
    """,
    class_query="""
        [
            (class name: (constant) @class.name) @class.def
            (module name: (constant) @class.name) @class.def
        ]
    """,
    call_query="""
        (call method: (identifier) @call.name) @call.expr
    """,
)
