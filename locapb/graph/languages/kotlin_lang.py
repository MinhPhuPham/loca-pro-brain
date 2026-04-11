"""Kotlin language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

KOTLIN_CONFIG = LanguageConfig(
    name="kotlin",
    extensions=[".kt", ".kts"],
    tree_sitter_package="tree_sitter_kotlin",
    function_query="""
        (function_declaration
            (simple_identifier) @func.name
            (function_value_parameters) @func.params
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration
                (type_identifier) @class.name
                (class_body)? @class.body
            ) @class.def
            (object_declaration
                (type_identifier) @class.name
                (class_body)? @class.body
            ) @class.def
        ]
    """,
    import_query="""
        (import_header
            (identifier) @import.path
        )
    """,
    call_query="""
        (call_expression
            (simple_identifier) @call.name
        ) @call.expr
    """,
    test_patterns=[
        "Test",
        "@Test",
        "test",
        "Test.kt",
    ],
    decorator_query="""
        (annotation
            (user_type (type_identifier) @decorator.name)
        )
    """,
)
