"""Java language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

JAVA_CONFIG = LanguageConfig(
    name="java",
    extensions=[".java"],
    tree_sitter_package="tree_sitter_java",
    function_query="""
        (method_declaration
            name: (identifier) @func.name
            parameters: (formal_parameters) @func.params
            type: (_)? @func.return_type
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration
                name: (identifier) @class.name
                body: (class_body) @class.body
            ) @class.def
            (interface_declaration
                name: (identifier) @class.name
                body: (interface_body) @class.body
            ) @class.def
            (enum_declaration
                name: (identifier) @class.name
                body: (enum_body) @class.body
            ) @class.def
        ]
    """,
    import_query="""
        (import_declaration
            (scoped_identifier) @import.path
        )
    """,
    call_query="""
        (method_invocation
            name: (identifier) @call.name
            arguments: (argument_list) @call.args
        ) @call.expr
    """,
    test_patterns=[
        "Test",
        "@Test",
        "test",
    ],
    decorator_query="""
        (marker_annotation
            name: (identifier) @decorator.name
        )
        (annotation
            name: (identifier) @decorator.name
        )
    """,
)
