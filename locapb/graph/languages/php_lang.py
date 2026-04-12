"""PHP language configuration for Tree-sitter parsing.

Key PHP patterns:
- function_definition (standalone) + method_declaration (in class)
- class/interface/trait/enum declarations
- namespace use declarations for imports
- $this-> for instance method calls
- :: for static method calls
"""

from locapb.graph.languages import LanguageConfig

PHP_CONFIG = LanguageConfig(
    name="php",
    extensions=[".php"],
    tree_sitter_package="tree_sitter_php",

    function_types=["function_definition", "method_declaration"],
    class_types=["class_declaration", "interface_declaration", "trait_declaration", "enum_declaration"],
    import_types=["namespace_use_declaration"],
    call_types=["function_call_expression", "member_call_expression", "scoped_call_expression"],
    wrapper_types=[],

    self_prefixes=["$this->", "self::", "static::"],
    test_patterns=["test", "Test", "Test.php", "@test"],
    entry_patterns=["index", "main"],
    entry_decorators=[],

    function_query="""
        [
            (function_definition name: (name) @func.name) @func.def
            (method_declaration name: (name) @func.name) @func.def
        ]
    """,
    class_query="""
        [
            (class_declaration name: (name) @class.name) @class.def
            (interface_declaration name: (name) @class.name) @class.def
            (trait_declaration name: (name) @class.name) @class.def
            (enum_declaration name: (name) @class.name) @class.def
        ]
    """,
    call_query="""
        [
            (function_call_expression function: (name) @call.name) @call.expr
            (member_call_expression name: (name) @call.name) @call.expr
            (scoped_call_expression name: (name) @call.name) @call.expr
        ]
    """,
)
