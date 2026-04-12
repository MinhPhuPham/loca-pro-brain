"""TypeScript/JavaScript language configuration for Tree-sitter parsing."""

from locapb.graph.languages import LanguageConfig

TYPESCRIPT_CONFIG = LanguageConfig(
    name="typescript",
    extensions=[".ts", ".tsx"],
    tree_sitter_package="tree_sitter_typescript",

    # AST node types
    function_types=["function_declaration", "method_definition"],
    class_types=["class_declaration", "abstract_class_declaration", "interface_declaration"],
    import_types=["import_statement"],
    call_types=["call_expression"],
    wrapper_types=["export_statement"],

    # TypeScript: this. prefix on instance method calls
    self_prefixes=["this."],

    # Test detection
    test_patterns=["test", "it(", "describe(", ".test.", ".spec.", "__tests__"],

    # Entry point detection
    entry_patterns=["main", "handler", "app", "server", "index"],
    entry_decorators=["@Injectable", "@Controller", "@Component", "@Module"],

    function_query="""
        [
            (function_declaration name: (identifier) @func.name)
            (method_definition name: (property_identifier) @func.name)
        ]
    """,
    class_query="""
        (class_declaration name: (type_identifier) @class.name)
    """,
    import_query="""
        (import_statement source: (string) @import.source)
    """,
    call_query="""
        (call_expression
            function: [
                (identifier) @call.name
                (member_expression property: (property_identifier) @call.prop)
            ]
        )
    """,
)

JAVASCRIPT_CONFIG = LanguageConfig(
    name="javascript",
    extensions=[".js", ".jsx", ".mjs", ".cjs"],
    tree_sitter_package="tree_sitter_javascript",

    function_types=["function_declaration", "method_definition"],
    class_types=["class_declaration"],
    import_types=["import_statement"],
    call_types=["call_expression"],
    wrapper_types=["export_statement"],

    self_prefixes=["this."],
    test_patterns=TYPESCRIPT_CONFIG.test_patterns,
    entry_patterns=TYPESCRIPT_CONFIG.entry_patterns,

    function_query=TYPESCRIPT_CONFIG.function_query,
    class_query=TYPESCRIPT_CONFIG.class_query,
    import_query=TYPESCRIPT_CONFIG.import_query,
    call_query=TYPESCRIPT_CONFIG.call_query,
)
