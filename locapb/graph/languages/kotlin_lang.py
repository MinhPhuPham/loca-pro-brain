"""Kotlin language configuration for Tree-sitter parsing.

Key Kotlin patterns for code graph:
- Extension functions: fun String.toSlug() → function with receiver type
- Delegation: class Foo : List<T> by impl → DEPENDS_ON
- Companion objects → CONTAINS from class
- Coroutines: suspend fun, launch{}, async{} → async call chains
- Data classes → auto-generated methods (copy, equals, hashCode)
"""

from locapb.graph.languages import LanguageConfig

KOTLIN_CONFIG = LanguageConfig(
    name="kotlin",
    extensions=[".kt", ".kts"],
    tree_sitter_package="tree_sitter_kotlin",

    # AST node types (fwcd/tree-sitter-kotlin)
    function_types=["function_declaration"],
    class_types=["class_declaration", "object_declaration"],
    import_types=["import_header"],
    call_types=["call_expression"],
    wrapper_types=[],  # Kotlin annotations don't wrap definitions

    self_prefixes=["this."],
    test_patterns=["Test", "@Test", "test", "Test.kt"],
    entry_patterns=["main", "fun main"],
    entry_decorators=["@Test", "@SpringBootApplication", "@RestController"],

    function_query="""
        (function_declaration
            (simple_identifier) @func.name
            (function_value_parameters) @func.params
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration (type_identifier) @class.name) @class.def
            (object_declaration (type_identifier) @class.name) @class.def
        ]
    """,
    import_query="""
        (import_header (identifier) @import.path)
    """,
    call_query="""
        (call_expression (simple_identifier) @call.name) @call.expr
    """,
)
