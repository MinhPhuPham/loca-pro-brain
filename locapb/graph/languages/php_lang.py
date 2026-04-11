"""PHP language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

PHP_CONFIG = LanguageConfig(
    name="php",
    extensions=[".php"],
    tree_sitter_package="tree_sitter_php",
    function_query="""
        [
            (function_definition
                name: (name) @func.name
                parameters: (formal_parameters) @func.params
                return_type: (_)? @func.return_type
            ) @func.def
            (method_declaration
                name: (name) @func.name
                parameters: (formal_parameters) @func.params
                return_type: (_)? @func.return_type
            ) @func.def
        ]
    """,
    class_query="""
        [
            (class_declaration
                name: (name) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (interface_declaration
                name: (name) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (trait_declaration
                name: (name) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (enum_declaration
                name: (name) @class.name
                body: (enum_declaration_list) @class.body
            ) @class.def
        ]
    """,
    import_query="""
        [
            (namespace_use_declaration
                (namespace_use_clause
                    (qualified_name) @import.path
                )
            )
        ]
    """,
    call_query="""
        [
            (function_call_expression
                function: (name) @call.name
                arguments: (arguments) @call.args
            ) @call.expr
            (member_call_expression
                name: (name) @call.name
                arguments: (arguments) @call.args
            ) @call.expr
            (scoped_call_expression
                name: (name) @call.name
                arguments: (arguments) @call.args
            ) @call.expr
        ]
    """,
    test_patterns=[
        "test",
        "Test",
        "Test.php",
        "@test",
    ],
)
