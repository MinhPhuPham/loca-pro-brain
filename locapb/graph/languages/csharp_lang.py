"""C# language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

CSHARP_CONFIG = LanguageConfig(
    name="csharp",
    extensions=[".cs"],
    tree_sitter_package="tree_sitter_c_sharp",
    function_query="""
        (method_declaration
            name: (identifier) @func.name
            parameters: (parameter_list) @func.params
            returns: (_)? @func.return_type
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration
                name: (identifier) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (interface_declaration
                name: (identifier) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (struct_declaration
                name: (identifier) @class.name
                body: (declaration_list) @class.body
            ) @class.def
            (enum_declaration
                name: (identifier) @class.name
                body: (enum_member_declaration_list) @class.body
            ) @class.def
        ]
    """,
    import_query="""
        (using_directive
            (qualified_name) @import.path
        )
    """,
    call_query="""
        (invocation_expression
            function: [
                (identifier) @call.name
                (member_access_expression
                    name: (identifier) @call.name
                )
            ]
        ) @call.expr
    """,
    test_patterns=[
        "Test",
        "[Test]",
        "[Fact]",
        "[Theory]",
        "test",
    ],
    decorator_query="""
        (attribute
            name: (identifier) @decorator.name
        )
    """,
)
