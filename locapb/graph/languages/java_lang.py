"""Java language configuration for Tree-sitter parsing.

Key Java patterns:
- class extends/implements: class Foo extends Bar implements IFoo
- method_declaration + constructor_declaration
- Annotations: @Override, @Test, @Inject
- import_declaration for package imports
"""

from locapb.graph.languages import LanguageConfig

JAVA_CONFIG = LanguageConfig(
    name="java",
    extensions=[".java"],
    tree_sitter_package="tree_sitter_java",

    function_types=["method_declaration", "constructor_declaration"],
    class_types=["class_declaration", "interface_declaration", "enum_declaration"],
    import_types=["import_declaration"],
    call_types=["method_invocation"],
    wrapper_types=[],

    self_prefixes=["this."],
    test_patterns=["Test", "@Test", "test"],
    entry_patterns=["main", "public static void main"],
    entry_decorators=["@SpringBootApplication", "@RestController", "@Test"],

    function_query="""
        (method_declaration name: (identifier) @func.name
            parameters: (formal_parameters) @func.params) @func.def
    """,
    class_query="""
        [
            (class_declaration name: (identifier) @class.name) @class.def
            (interface_declaration name: (identifier) @class.name) @class.def
            (enum_declaration name: (identifier) @class.name) @class.def
        ]
    """,
    import_query="""
        (import_declaration (scoped_identifier) @import.path)
    """,
    call_query="""
        (method_invocation name: (identifier) @call.name) @call.expr
    """,
)
