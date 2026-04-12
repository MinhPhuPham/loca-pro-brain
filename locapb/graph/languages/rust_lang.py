"""Rust language configuration for Tree-sitter parsing.

Key Rust patterns:
- impl blocks: impl Type { fn method() } — methods belong to type
- trait definitions with required methods
- use declarations for imports (can be nested: use std::collections::{HashMap, HashSet})
- self/Self references for method calls
- macro invocations: println!(), vec![]
"""

from locapb.graph.languages import LanguageConfig

RUST_CONFIG = LanguageConfig(
    name="rust",
    extensions=[".rs"],
    tree_sitter_package="tree_sitter_rust",

    function_types=["function_item"],
    class_types=["struct_item", "enum_item", "trait_item", "impl_item"],
    import_types=["use_declaration"],
    call_types=["call_expression"],
    wrapper_types=[],

    self_prefixes=["self."],
    test_patterns=["test_", "#[test]", "#[cfg(test)]", "tests/"],
    entry_patterns=["main", "fn main"],
    entry_decorators=["#[tokio::main]", "#[actix_web::main]"],

    function_query="""
        (function_item name: (identifier) @func.name
            parameters: (parameters) @func.params) @func.def
    """,
    class_query="""
        [
            (struct_item name: (type_identifier) @class.name) @class.def
            (enum_item name: (type_identifier) @class.name) @class.def
            (trait_item name: (type_identifier) @class.name) @class.def
            (impl_item type: (type_identifier) @class.name) @class.def
        ]
    """,
    import_query="""
        (use_declaration argument: (_) @import.path)
    """,
    call_query="""
        (call_expression function: [
            (identifier) @call.name
            (field_expression field: (field_identifier) @call.field)
            (scoped_identifier) @call.scoped
        ]) @call.expr
    """,
)
