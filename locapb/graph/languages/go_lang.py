"""Go language configuration for Tree-sitter parsing.

Key Go patterns:
- Methods have receiver type: func (s *Server) Handle()
- Interfaces defined via type_declaration with interface_type
- No self/this — receiver is explicit first param
- goroutines: go func() {} — concurrent call
"""

from locapb.graph.languages import LanguageConfig

GO_CONFIG = LanguageConfig(
    name="go",
    extensions=[".go"],
    tree_sitter_package="tree_sitter_go",

    function_types=["function_declaration", "method_declaration"],
    class_types=["type_declaration"],
    import_types=["import_declaration"],
    call_types=["call_expression"],
    wrapper_types=[],

    self_prefixes=[],  # Go has no self/this
    test_patterns=["Test", "_test.go"],
    entry_patterns=["main", "init"],
    entry_decorators=[],

    function_query="""
        [
            (function_declaration name: (identifier) @func.name
                parameters: (parameter_list) @func.params) @func.def
            (method_declaration name: (field_identifier) @func.name
                parameters: (parameter_list) @func.params) @func.def
        ]
    """,
    class_query="""
        (type_declaration (type_spec name: (type_identifier) @class.name)) @class.def
    """,
    import_query="""
        (import_declaration (import_spec path: (interpreted_string_literal) @import.path))
    """,
    call_query="""
        (call_expression function: [
            (identifier) @call.name
            (selector_expression field: (field_identifier) @call.field)
        ]) @call.expr
    """,
)
