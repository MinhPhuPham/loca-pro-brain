"""Swift language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

SWIFT_CONFIG = LanguageConfig(
    name="swift",
    extensions=[".swift"],
    tree_sitter_package="tree_sitter_swift",
    function_query="""
        (function_declaration
            name: (simple_identifier) @func.name
            (parameter) @func.params
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration
                name: (type_identifier) @class.name
                body: (class_body) @class.body
            ) @class.def
            (protocol_declaration
                name: (type_identifier) @class.name
                body: (protocol_body) @class.body
            ) @class.def
            (struct_declaration
                name: (type_identifier) @class.name
                body: (class_body) @class.body
            ) @class.def
            (enum_declaration
                name: (type_identifier) @class.name
                body: (enum_class_body) @class.body
            ) @class.def
        ]
    """,
    import_query="""
        (import_declaration
            (identifier) @import.path
        )
    """,
    call_query="""
        (call_expression
            (simple_identifier) @call.name
        ) @call.expr
    """,
    test_patterns=[
        "test",
        "Test",
        "XCTest",
        "Tests.swift",
    ],
    decorator_query="""
        (attribute
            (user_type (type_identifier) @decorator.name)
        )
    """,
)
