"""TypeScript/JavaScript language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

TYPESCRIPT_CONFIG = LanguageConfig(
    name="typescript",
    extensions=[".ts", ".tsx"],
    tree_sitter_package="tree_sitter_typescript",
    function_query="""
        [
            (function_declaration
                name: (identifier) @func.name
                parameters: (formal_parameters) @func.params
                return_type: (type_annotation)? @func.return_type
            ) @func.def
            (arrow_function
                parameters: (formal_parameters) @func.params
            ) @func.def
            (method_definition
                name: (property_identifier) @func.name
                parameters: (formal_parameters) @func.params
                return_type: (type_annotation)? @func.return_type
            ) @func.def
        ]
    """,
    class_query="""
        (class_declaration
            name: (type_identifier) @class.name
            (class_heritage)? @class.heritage
        ) @class.def
    """,
    import_query="""
        (import_statement
            source: (string) @import.source
        ) @import.stmt
    """,
    call_query="""
        (call_expression
            function: [
                (identifier) @call.name
                (member_expression
                    object: (_) @call.object
                    property: (property_identifier) @call.prop
                )
            ]
        ) @call.expr
    """,
    test_patterns=[
        "test",
        "it(",
        "describe(",
        ".test.",
        ".spec.",
        "__tests__",
    ],
)

JAVASCRIPT_CONFIG = LanguageConfig(
    name="javascript",
    extensions=[".js", ".jsx", ".mjs", ".cjs"],
    tree_sitter_package="tree_sitter_javascript",
    function_query=TYPESCRIPT_CONFIG.function_query,
    class_query=TYPESCRIPT_CONFIG.class_query,
    import_query=TYPESCRIPT_CONFIG.import_query,
    call_query=TYPESCRIPT_CONFIG.call_query,
    test_patterns=TYPESCRIPT_CONFIG.test_patterns,
)
