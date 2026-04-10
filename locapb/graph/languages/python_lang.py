"""Python language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

PYTHON_CONFIG = LanguageConfig(
    name="python",
    extensions=[".py"],
    tree_sitter_package="tree_sitter_python",
    function_query="""
        (function_definition
            name: (identifier) @func.name
            parameters: (parameters) @func.params
            return_type: (type)? @func.return_type
        ) @func.def
    """,
    class_query="""
        (class_definition
            name: (identifier) @class.name
            superclasses: (argument_list)? @class.bases
        ) @class.def
    """,
    import_query="""
        [
            (import_statement
                name: (dotted_name) @import.module
            )
            (import_from_statement
                module_name: (dotted_name) @import.from
                name: (dotted_name) @import.name
            )
            (import_from_statement
                module_name: (relative_import) @import.relative
            )
        ]
    """,
    call_query="""
        (call
            function: [
                (identifier) @call.name
                (attribute
                    object: (_) @call.object
                    attribute: (identifier) @call.attr
                )
            ]
        ) @call.expr
    """,
    test_patterns=[
        "test_",
        "_test",
        "Test",
    ],
    decorator_query="""
        (decorator
            (identifier) @decorator.name
        )
        (decorator
            (call
                function: (attribute) @decorator.attr
            )
        )
    """,
)
