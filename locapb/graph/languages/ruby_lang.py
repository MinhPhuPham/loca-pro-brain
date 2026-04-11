"""Ruby language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

RUBY_CONFIG = LanguageConfig(
    name="ruby",
    extensions=[".rb", ".rake", ".gemspec"],
    tree_sitter_package="tree_sitter_ruby",
    function_query="""
        [
            (method
                name: (identifier) @func.name
                parameters: (method_parameters)? @func.params
            ) @func.def
            (singleton_method
                name: (identifier) @func.name
                parameters: (method_parameters)? @func.params
            ) @func.def
        ]
    """,
    class_query="""
        [
            (class
                name: (constant) @class.name
                body: (_) @class.body
            ) @class.def
            (module
                name: (constant) @class.name
                body: (_) @class.body
            ) @class.def
        ]
    """,
    import_query="""
        [
            (call
                method: (identifier) @_method
                arguments: (argument_list (string (string_content) @import.path))
                (#match? @_method "^(require|require_relative|load)$")
            )
        ]
    """,
    call_query="""
        (call
            method: (identifier) @call.name
            arguments: (argument_list)? @call.args
        ) @call.expr
    """,
    test_patterns=[
        "test_",
        "_test.rb",
        "_spec.rb",
        "describe",
        "it ",
    ],
)
