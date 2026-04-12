"""C# language configuration for Tree-sitter parsing.

Key C# patterns:
- class/struct/interface/enum declarations
- method_declaration + constructor_declaration
- Attributes: [Test], [HttpGet], [Inject]
- using directives for imports
- Properties with get/set
"""

from locapb.graph.languages import LanguageConfig

CSHARP_CONFIG = LanguageConfig(
    name="csharp",
    extensions=[".cs"],
    tree_sitter_package="tree_sitter_c_sharp",

    function_types=["method_declaration", "constructor_declaration"],
    class_types=["class_declaration", "interface_declaration", "struct_declaration", "enum_declaration"],
    import_types=["using_directive"],
    call_types=["invocation_expression"],
    wrapper_types=[],

    self_prefixes=["this."],
    test_patterns=["Test", "[Test]", "[Fact]", "[Theory]", "test"],
    entry_patterns=["Main", "static void Main"],
    entry_decorators=["[ApiController]", "[HttpGet]", "[Test]"],

    function_query="""
        (method_declaration name: (identifier) @func.name
            parameters: (parameter_list) @func.params) @func.def
    """,
    class_query="""
        [
            (class_declaration name: (identifier) @class.name) @class.def
            (interface_declaration name: (identifier) @class.name) @class.def
            (struct_declaration name: (identifier) @class.name) @class.def
            (enum_declaration name: (identifier) @class.name) @class.def
        ]
    """,
    import_query="""
        (using_directive (qualified_name) @import.path)
    """,
    call_query="""
        (invocation_expression function: [
            (identifier) @call.name
            (member_access_expression name: (identifier) @call.name)
        ]) @call.expr
    """,
)
