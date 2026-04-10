"""Rust language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

RUST_CONFIG = LanguageConfig(
    name="rust",
    extensions=[".rs"],
    tree_sitter_package="tree_sitter_rust",
    function_query="""
        [
            (function_item
                name: (identifier) @func.name
                parameters: (parameters) @func.params
                return_type: (_)? @func.return_type
            ) @func.def
        ]
    """,
    class_query="""
        [
            (struct_item
                name: (type_identifier) @class.name
            ) @class.def
            (enum_item
                name: (type_identifier) @class.name
            ) @class.def
            (trait_item
                name: (type_identifier) @class.name
            ) @class.def
            (impl_item
                type: (type_identifier) @class.name
            ) @class.def
        ]
    """,
    import_query="""
        (use_declaration
            argument: (_) @import.path
        )
    """,
    call_query="""
        (call_expression
            function: [
                (identifier) @call.name
                (field_expression
                    field: (field_identifier) @call.field
                )
                (scoped_identifier) @call.scoped
            ]
        ) @call.expr
    """,
    test_patterns=[
        "test_",
        "#[test]",
        "#[cfg(test)]",
        "tests/",
    ],
)
