"""Go language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

GO_CONFIG = LanguageConfig(
    name="go",
    extensions=[".go"],
    tree_sitter_package="tree_sitter_go",
    function_query="""
        [
            (function_declaration
                name: (identifier) @func.name
                parameters: (parameter_list) @func.params
                result: (_)? @func.return_type
            ) @func.def
            (method_declaration
                name: (field_identifier) @func.name
                parameters: (parameter_list) @func.params
                result: (_)? @func.return_type
            ) @func.def
        ]
    """,
    class_query="""
        (type_declaration
            (type_spec
                name: (type_identifier) @class.name
                type: (struct_type) @class.body
            )
        ) @class.def
    """,
    import_query="""
        (import_declaration
            (import_spec
                path: (interpreted_string_literal) @import.path
            )
        )
    """,
    call_query="""
        (call_expression
            function: [
                (identifier) @call.name
                (selector_expression
                    operand: (_) @call.object
                    field: (field_identifier) @call.field
                )
            ]
        ) @call.expr
    """,
    test_patterns=[
        "Test",
        "_test.go",
    ],
)
