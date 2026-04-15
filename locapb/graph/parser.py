"""Tree-sitter based code parser. Extracts nodes (functions, classes, etc.) and edges (calls, imports)."""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter

from locapb.graph.languages import LanguageConfig, get_language_for_file

logger = logging.getLogger(__name__)

# Cache loaded Tree-sitter languages
_language_cache: dict[str, tree_sitter.Language] = {}


def _get_ts_language(config: LanguageConfig) -> tree_sitter.Language:
    """Load and cache a Tree-sitter language."""
    if config.name not in _language_cache:
        module = importlib.import_module(config.tree_sitter_package)
        _language_cache[config.name] = tree_sitter.Language(module.language())
    return _language_cache[config.name]


@dataclass
class ParsedNode:
    """A code entity extracted from source."""

    qualified_name: str
    kind: str  # File, Class, Function, Test, Type
    name: str
    file_path: str
    line_start: int
    line_end: int
    params: str | None = None  # JSON
    return_type: str | None = None
    modifiers: list[str] = field(default_factory=list)
    docstring: str | None = None  # First line of docstring


@dataclass
class ParsedEdge:
    """A relationship between code entities."""

    source: str  # qualified_name
    target: str  # qualified_name or unresolved name
    kind: str  # CALLS, IMPORTS_FROM, INHERITS, CONTAINS
    line: int | None = None


@dataclass
class ParseResult:
    """Result of parsing a single file."""

    file_path: str
    file_hash: str
    language: str
    nodes: list[ParsedNode] = field(default_factory=list)
    edges: list[ParsedEdge] = field(default_factory=list)


def compute_file_hash(path: Path) -> str:
    """SHA-256 hash of file content."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _node_text(node: tree_sitter.Node) -> str:
    """Get text content of a tree-sitter node."""
    return node.text.decode("utf-8") if node.text else ""


def _is_test_file(file_path: str, config: LanguageConfig) -> bool:
    """Check if a file is a test file."""
    name = Path(file_path).name.lower()
    path_lower = file_path.lower()
    return any(
        pattern in name or pattern in path_lower
        for pattern in config.test_patterns
    )


def _is_test_function(name: str, config: LanguageConfig) -> bool:
    """Check if a function name matches test patterns."""
    name_lower = name.lower()
    return any(
        name_lower.startswith(p.lower()) or name_lower.endswith(p.lower())
        for p in config.test_patterns
        if not p.endswith("(") and "/" not in p and "." not in p
    )


def _extract_docstring(node: tree_sitter.Node) -> str | None:
    """Extract the first line of a function/class docstring.

    Python: body → first expression_statement → string child
    Other languages: body → first comment child
    """
    body = node.child_by_field_name("body")
    if not body:
        return None

    for child in body.children:
        # Python docstring: expression_statement containing a string literal
        if child.type == "expression_statement":
            for sub in child.children:
                if sub.type == "string":
                    text = _node_text(sub).strip("\"'").strip()
                    # Get first line only
                    first_line = text.split("\n")[0].strip()
                    if first_line and len(first_line) > 3:
                        return first_line[:200]
            break  # Only check FIRST statement
        # JS/TS/Swift/Kotlin: comment before body
        elif child.type == "comment":
            text = _node_text(child).strip("/*#/ \t\n")
            first_line = text.split("\n")[0].strip()
            if first_line and len(first_line) > 3:
                return first_line[:200]
            break
        # If first child is not a docstring/comment, stop looking
        elif child.type not in ("newline", "indent", "NEWLINE", "INDENT"):
            break

    return None


def parse_file(file_path: Path, repo_root: Path) -> ParseResult | None:
    """Parse a single source file and extract nodes + edges."""
    rel_path = str(file_path.relative_to(repo_root))
    config = get_language_for_file(rel_path)
    if config is None:
        return None

    try:
        source = file_path.read_bytes()
    except (OSError, PermissionError):
        logger.warning("Cannot read file: %s", file_path)
        return None

    file_hash = hashlib.sha256(source).hexdigest()

    # For TypeScript, we need to handle .tsx separately
    ts_lang = _get_ts_language(config)
    parser = tree_sitter.Parser(ts_lang)
    tree = parser.parse(source)

    result = ParseResult(
        file_path=rel_path,
        file_hash=file_hash,
        language=config.name,
    )

    is_test = _is_test_file(rel_path, config)

    # Add file node
    file_qname = rel_path
    result.nodes.append(ParsedNode(
        qualified_name=file_qname,
        kind="File",
        name=file_path.name,
        file_path=rel_path,
        line_start=1,
        line_end=source.count(b"\n") + 1,
    ))

    # Extract nodes using tree traversal (more reliable than queries for Phase 1)
    _extract_nodes_recursive(
        tree.root_node, file_qname, rel_path, is_test, config, result
    )

    return result


def _extract_nodes_recursive(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int = 0,
) -> None:
    """Recursively walk the AST to extract functions, classes, and their relationships.

    Uses config.function_types/class_types/import_types/wrapper_types to dispatch.
    Language-specific handlers (Python, TypeScript) are used when available,
    falling back to generic handlers for other languages.
    """

    for child in node.children:
        # 1. Function definitions
        if child.type in config.function_types:
            if config.name == "python":
                _extract_python_function(child, parent_qname, file_path, is_test_file, config, result, depth)
            elif config.name in ("typescript", "javascript"):
                _extract_ts_function(child, parent_qname, file_path, is_test_file, config, result, depth)
            else:
                _extract_generic_function(child, parent_qname, file_path, is_test_file, config, result, depth)

        # 2. Class/struct/protocol/interface definitions
        elif child.type in config.class_types:
            if config.name == "python":
                _extract_python_class(child, parent_qname, file_path, is_test_file, config, result, depth)
            elif config.name in ("typescript", "javascript"):
                _extract_ts_class(child, parent_qname, file_path, is_test_file, config, result, depth)
            else:
                _extract_generic_class(child, parent_qname, file_path, config, result, depth)

        # 3. Import statements
        elif child.type in config.import_types:
            if config.name == "python":
                _extract_python_import(child, parent_qname, file_path, result)
            elif config.name in ("typescript", "javascript"):
                _extract_ts_import(child, parent_qname, file_path, result)
            else:
                _extract_generic_import(child, parent_qname, file_path, result)

        # 4. Wrapper nodes (decorated_definition, export_statement) — unwrap and recurse
        elif child.type in config.wrapper_types:
            _extract_nodes_recursive(child, parent_qname, file_path, is_test_file, config, result, depth)

        # 5. TypeScript-specific: arrow functions in variable declarations
        elif config.name in ("typescript", "javascript") and child.type in ("lexical_declaration", "variable_declaration"):
            _extract_ts_variable_functions(child, parent_qname, file_path, is_test_file, config, result, depth)

        # 6. Everything else: extract calls (handles expression, return, assignment, if, for...)
        else:
            _extract_calls(child, parent_qname, file_path, config, result)


def _extract_generic_function(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    """Generic function extraction for Go/Rust and other languages."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    is_test = is_test_file and _is_test_function(name, config)
    kind = "Test" if is_test else "Function"

    params_node = node.child_by_field_name("parameters")
    params = _node_text(params_node) if params_node else None
    ret_node = node.child_by_field_name("return_type") or node.child_by_field_name("result")
    return_type = _node_text(ret_node) if ret_node else None

    result.nodes.append(ParsedNode(
        qualified_name=qname, kind=kind, name=name, file_path=file_path,
        line_start=line_start, line_end=line_end, params=params, return_type=return_type,
    ))
    result.edges.append(ParsedEdge(source=parent_qname, target=qname, kind="CONTAINS", line=line_start))

    if is_test:
        _detect_test_target(node, qname, file_path, result)

    body = node.child_by_field_name("body")
    if body:
        _extract_calls(body, qname, file_path, config, result)
        _extract_nodes_recursive(body, qname, file_path, is_test_file, config, result, depth + 1)


def _extract_generic_class(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    """Generic struct/class/trait extraction for Go/Rust."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        # For Go type_declaration, dig into type_spec
        for child in node.children:
            if child.type == "type_spec":
                name_node = child.child_by_field_name("name")
                break
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    result.nodes.append(ParsedNode(
        qualified_name=qname, kind="Class", name=name, file_path=file_path,
        line_start=line_start, line_end=line_end,
    ))
    result.edges.append(ParsedEdge(source=parent_qname, target=qname, kind="CONTAINS", line=line_start))

    body = node.child_by_field_name("body")
    if body:
        _extract_nodes_recursive(body, qname, file_path, False, config, result, depth + 1)


def _extract_generic_import(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    result: ParseResult,
) -> None:
    """Generic import extraction for Go/Rust."""
    line = node.start_point[0] + 1
    # Find any string literal children (import paths)
    for child in node.children:
        if child.type in ("interpreted_string_literal", "raw_string_literal"):
            path = _node_text(child).strip('"').strip("'")
            result.edges.append(ParsedEdge(source=parent_qname, target=path, kind="IMPORTS_FROM", line=line))
        elif child.type == "import_spec":
            path_node = child.child_by_field_name("path")
            if path_node:
                path = _node_text(path_node).strip('"')
                result.edges.append(ParsedEdge(source=parent_qname, target=path, kind="IMPORTS_FROM", line=line))
        elif child.type == "import_spec_list":
            for spec in child.children:
                if spec.type == "import_spec":
                    path_node = spec.child_by_field_name("path")
                    if path_node:
                        path = _node_text(path_node).strip('"')
                        result.edges.append(ParsedEdge(source=parent_qname, target=path, kind="IMPORTS_FROM", line=line))
        # Rust use_declaration — grab the scoped identifier
        elif child.type in ("scoped_identifier", "use_wildcard", "scoped_use_list", "identifier"):
            path = _node_text(child)
            if path:
                result.edges.append(ParsedEdge(source=parent_qname, target=path, kind="IMPORTS_FROM", line=line))


def _extract_python_function(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    name_node = node.child_by_field_name("name")
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    # Determine if test
    is_test = is_test_file and _is_test_function(name, config)
    kind = "Test" if is_test else "Function"

    # Extract params
    params_node = node.child_by_field_name("parameters")
    params = _node_text(params_node) if params_node else None

    # Extract return type
    ret_node = node.child_by_field_name("return_type")
    return_type = _node_text(ret_node) if ret_node else None

    # Check for decorators/modifiers
    modifiers = []
    for child in node.children:
        if child.type == "decorator":
            modifiers.append(_node_text(child))

    # Check for async
    prev = node.prev_named_sibling
    if any(_node_text(c) == "async" for c in node.children if c.type == "async"):
        modifiers.append("async")

    # Extract docstring (first line of triple-quote string)
    docstring = _extract_docstring(node)

    result.nodes.append(ParsedNode(
        qualified_name=qname,
        kind=kind,
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
        params=params,
        return_type=return_type,
        modifiers=modifiers,
        docstring=docstring,
    ))

    # CONTAINS edge
    result.edges.append(ParsedEdge(
        source=parent_qname,
        target=qname,
        kind="CONTAINS",
        line=line_start,
    ))

    # If test, try to detect what it tests
    if is_test:
        _detect_test_target(node, qname, file_path, result)

    # Recurse into function body — _extract_nodes_recursive handles call extraction
    # via expression_statement → _extract_calls. No separate _extract_calls needed.
    body = node.child_by_field_name("body")
    if body:
        _extract_nodes_recursive(body, qname, file_path, is_test_file, config, result, depth + 1)


def _extract_python_class(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    name_node = node.child_by_field_name("name")
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    result.nodes.append(ParsedNode(
        qualified_name=qname,
        kind="Class",
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
    ))

    result.edges.append(ParsedEdge(
        source=parent_qname,
        target=qname,
        kind="CONTAINS",
        line=line_start,
    ))

    # Extract base classes (INHERITS edges)
    bases_node = node.child_by_field_name("superclasses")
    if bases_node:
        for arg in bases_node.children:
            if arg.type == "identifier":
                base_name = _node_text(arg)
                result.edges.append(ParsedEdge(
                    source=qname,
                    target=base_name,
                    kind="INHERITS",
                    line=line_start,
                ))

    # Recurse into class body
    body = node.child_by_field_name("body")
    if body:
        _extract_nodes_recursive(body, qname, file_path, is_test_file, config, result, depth + 1)


def _extract_python_import(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    result: ParseResult,
) -> None:
    """Extract import edges from Python import statements."""
    line = node.start_point[0] + 1

    if node.type == "import_statement":
        for child in node.children:
            if child.type == "dotted_name":
                module = _node_text(child)
                result.edges.append(ParsedEdge(
                    source=parent_qname,
                    target=module,
                    kind="IMPORTS_FROM",
                    line=line,
                ))
    elif node.type == "import_from_statement":
        module_node = node.child_by_field_name("module_name")
        if module_node:
            module = _node_text(module_node)
            result.edges.append(ParsedEdge(
                source=parent_qname,
                target=module,
                kind="IMPORTS_FROM",
                line=line,
            ))


def _extract_ts_function(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    name_node = node.child_by_field_name("name")
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    is_test = is_test_file and _is_test_function(name, config)
    kind = "Test" if is_test else "Function"

    params_node = node.child_by_field_name("parameters")
    params = _node_text(params_node) if params_node else None

    ret_node = node.child_by_field_name("return_type")
    return_type = _node_text(ret_node) if ret_node else None

    modifiers = []
    for child in node.children:
        text = _node_text(child)
        if text in ("async", "export", "static", "private", "public", "protected"):
            modifiers.append(text)

    result.nodes.append(ParsedNode(
        qualified_name=qname,
        kind=kind,
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
        params=params,
        return_type=return_type,
        modifiers=modifiers,
    ))

    result.edges.append(ParsedEdge(
        source=parent_qname,
        target=qname,
        kind="CONTAINS",
        line=line_start,
    ))

    if is_test:
        _detect_test_target(node, qname, file_path, result)

    body = node.child_by_field_name("body")
    if body:
        _extract_calls(body, qname, file_path, config, result)
        _extract_nodes_recursive(body, qname, file_path, is_test_file, config, result, depth + 1)


def _extract_ts_class(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    name_node = node.child_by_field_name("name")
    if not name_node:
        return

    name = _node_text(name_node)
    qname = f"{parent_qname}::{name}"
    line_start = node.start_point[0] + 1
    line_end = node.end_point[0] + 1

    result.nodes.append(ParsedNode(
        qualified_name=qname,
        kind="Class",
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
    ))

    result.edges.append(ParsedEdge(
        source=parent_qname,
        target=qname,
        kind="CONTAINS",
        line=line_start,
    ))

    # Extract heritage (extends/implements)
    for child in node.children:
        if child.type == "class_heritage":
            for clause in child.children:
                text = _node_text(clause)
                if "extends" in text:
                    # Find the class name after extends
                    for c in clause.children:
                        if c.type == "type_identifier":
                            result.edges.append(ParsedEdge(
                                source=qname, target=_node_text(c),
                                kind="INHERITS", line=line_start,
                            ))
                elif "implements" in text:
                    for c in clause.children:
                        if c.type == "type_identifier":
                            result.edges.append(ParsedEdge(
                                source=qname, target=_node_text(c),
                                kind="IMPLEMENTS", line=line_start,
                            ))

    body = node.child_by_field_name("body")
    if body:
        _extract_nodes_recursive(body, qname, file_path, is_test_file, config, result, depth + 1)


def _extract_ts_import(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    result: ParseResult,
) -> None:
    line = node.start_point[0] + 1
    for child in node.children:
        if child.type == "string":
            source = _node_text(child).strip("\"'")
            result.edges.append(ParsedEdge(
                source=parent_qname,
                target=source,
                kind="IMPORTS_FROM",
                line=line,
            ))


def _extract_ts_variable_functions(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    is_test_file: bool,
    config: LanguageConfig,
    result: ParseResult,
    depth: int,
) -> None:
    """Extract arrow functions assigned to const/let/var."""
    for declarator in node.children:
        if declarator.type == "variable_declarator":
            name_node = declarator.child_by_field_name("name")
            value_node = declarator.child_by_field_name("value")
            if name_node and value_node and value_node.type == "arrow_function":
                name = _node_text(name_node)
                qname = f"{parent_qname}::{name}"
                line_start = node.start_point[0] + 1
                line_end = node.end_point[0] + 1

                is_test = is_test_file and _is_test_function(name, config)
                kind = "Test" if is_test else "Function"

                params_node = value_node.child_by_field_name("parameters")
                params = _node_text(params_node) if params_node else None

                result.nodes.append(ParsedNode(
                    qualified_name=qname,
                    kind=kind,
                    name=name,
                    file_path=file_path,
                    line_start=line_start,
                    line_end=line_end,
                    params=params,
                ))

                result.edges.append(ParsedEdge(
                    source=parent_qname, target=qname,
                    kind="CONTAINS", line=line_start,
                ))

                _extract_calls(value_node, qname, file_path, config, result)


def _extract_calls(
    node: tree_sitter.Node,
    parent_qname: str,
    file_path: str,
    config: LanguageConfig,
    result: ParseResult,
) -> None:
    """Recursively find call expressions within a node."""
    if node.type == "call" or node.type == "call_expression":
        func = node.child_by_field_name("function")
        if func:
            call_name = _resolve_call_name(func)
            if call_name and len(call_name) > 1:
                line = node.start_point[0] + 1
                result.edges.append(ParsedEdge(
                    source=parent_qname,
                    target=call_name,
                    kind="CALLS",
                    line=line,
                ))
                # Side-effect detection: classify what this call DOES
                call_lower = call_name.lower()
                side_effect = _detect_side_effect(call_lower)
                if side_effect:
                    result.edges.append(ParsedEdge(
                        source=parent_qname,
                        target=call_name,
                        kind=side_effect,
                        line=line,
                    ))

    # Detect raise/throw statements as RAISES side-effect edges
    if node.type in ("raise_statement", "throw_statement"):
        raised = _node_text(node).strip()
        if raised:
            exception_name = raised.split("(")[0].replace("raise ", "").replace("throw ", "").strip()
            if exception_name and len(exception_name) > 1:
                result.edges.append(ParsedEdge(
                    source=parent_qname,
                    target=exception_name,
                    kind="RAISES",
                    line=node.start_point[0] + 1,
                ))

    for child in node.children:
        # Don't recurse into nested function/class definitions (they have their own scope)
        if child.type not in ("function_definition", "class_definition",
                              "function_declaration", "class_declaration",
                              "arrow_function", "method_definition"):
            _extract_calls(child, parent_qname, file_path, config, result)


def _resolve_call_name(node: tree_sitter.Node) -> str:
    """Resolve a call expression to a name string."""
    if node.type == "identifier":
        return _node_text(node)
    elif node.type in ("attribute", "member_expression"):
        obj = node.child_by_field_name("object")
        attr = node.child_by_field_name("attribute") or node.child_by_field_name("property")
        if obj and attr:
            obj_name = _resolve_call_name(obj)
            attr_name = _node_text(attr)
            return f"{obj_name}.{attr_name}"
    return _node_text(node)


# Side-effect markers for classifying what a call DOES (not just what it calls)
_SIDE_EFFECT_MARKERS = {
    "WRITES_DB": ["session.commit", "session.add", ".save(", ".create(", "insert", ".execute(", ".commit("],
    "CALLS_EXTERNAL": ["requests.", "httpx.", "aiohttp.", "fetch(", "urllib.", "http.client"],
    "RAISES": ["raise ", "throw "],
    "EMITS_EVENT": ["emit(", "publish(", "send_event(", "dispatch(", "notify("],
    "WRITES_FILE": [".write(", ".write_text(", ".write_bytes(", "open("],
}


def _detect_side_effect(call_name_lower: str) -> str | None:
    """Detect if a call has a side effect based on its name."""
    for effect_kind, markers in _SIDE_EFFECT_MARKERS.items():
        if any(marker in call_name_lower for marker in markers):
            return effect_kind
    return None


def _detect_test_target(
    node: tree_sitter.Node,
    test_qname: str,
    file_path: str,
    result: ParseResult,
) -> None:
    """Try to detect what function/class a test targets, based on calls within the test body."""
    body = node.child_by_field_name("body")
    if not body:
        return

    # Look for the first significant call in the test body
    calls = _find_calls(body)
    for call_name in calls[:3]:  # First 3 calls are most likely the target
        if not call_name.startswith("assert") and call_name not in ("print", "len", "str", "int"):
            result.edges.append(ParsedEdge(
                source=test_qname,
                target=call_name,
                kind="TESTED_BY",
                line=node.start_point[0] + 1,
            ))
            break


def _find_calls(node: tree_sitter.Node) -> list[str]:
    """Find all call names within a node."""
    calls = []
    if node.type in ("call", "call_expression"):
        func = node.child_by_field_name("function")
        if func:
            name = _resolve_call_name(func)
            if name:
                calls.append(name)
    for child in node.children:
        calls.extend(_find_calls(child))
    return calls
