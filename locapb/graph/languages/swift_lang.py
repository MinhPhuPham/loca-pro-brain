"""Swift/SwiftUI language configuration for Tree-sitter parsing.

Key Swift/SwiftUI patterns for code graph:
- View composition: VStack { Text("hello") } → CALLS (view instantiation)
- @State/@Binding → property wrappers stored in modifiers (data flow)
- Protocol conformance: struct Foo: View → IMPLEMENTS
- Extensions: extension Type { } → methods linked to extended type
- class_declaration covers: class, struct, enum, extension, actor
"""

from locapb.graph.languages import LanguageConfig

SWIFT_CONFIG = LanguageConfig(
    name="swift",
    extensions=[".swift"],
    tree_sitter_package="tree_sitter_swift",

    # AST node types
    function_types=["function_declaration", "init_declaration", "subscript_declaration"],
    class_types=["class_declaration", "protocol_declaration"],
    import_types=["import_declaration"],
    call_types=["call_expression"],
    wrapper_types=[],

    self_prefixes=["self."],
    test_patterns=["test", "Test", "XCTest", "Tests.swift"],
    entry_patterns=["main", "App", "WindowGroup"],
    entry_decorators=["@main", "@UIApplicationMain"],

    function_query="""
        (function_declaration
            name: (simple_identifier) @func.name
            (parameter) @func.params
        ) @func.def
    """,
    class_query="""
        [
            (class_declaration name: (type_identifier) @class.name) @class.def
            (protocol_declaration name: (type_identifier) @class.name) @class.def
        ]
    """,
    import_query="""
        (import_declaration (identifier) @import.path)
    """,
    call_query="""
        (call_expression (simple_identifier) @call.name) @call.expr
    """,
)
