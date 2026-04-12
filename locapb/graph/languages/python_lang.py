"""Python language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

PYTHON_CONFIG = LanguageConfig(
    name="python",
    extensions=[".py"],
    tree_sitter_package="tree_sitter_python",

    # AST node types
    function_types=["function_definition"],
    class_types=["class_definition"],
    import_types=["import_statement", "import_from_statement"],
    call_types=["call"],
    wrapper_types=["decorated_definition"],

    # Python-specific: self. prefix on instance method calls
    self_prefixes=["self."],

    # Test detection
    test_patterns=["test_", "_test", "Test"],

    # Entry point detection
    entry_patterns=["main", "__main__", "app", "create_app", "cli"],
    entry_decorators=[
        "@app.route", "@app.get", "@app.post", "@app.put", "@app.delete",
        "@router.", "@click.command", "@click.group",
        "@pytest.fixture", "@celery.task",
    ],

    # Tree-sitter query patterns (kept for reference)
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
            (import_statement name: (dotted_name) @import.module)
            (import_from_statement module_name: (dotted_name) @import.from)
        ]
    """,
    call_query="""
        (call
            function: [
                (identifier) @call.name
                (attribute object: (_) @call.object attribute: (identifier) @call.attr)
            ]
        ) @call.expr
    """,
)
