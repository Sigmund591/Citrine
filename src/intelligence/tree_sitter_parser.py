# Citrine
# src/intelligence/tree_sitter_parser.py
# Purpose: Tree-sitter parsing engine for non-Python languages (JS/TS/Rust/Go/C/C++).
# Owns: Language registry, thread-local parser lifecycle, symbol definitions, and single-pass reference extraction.
# Does NOT own: Python parsing (stdlib `ast`), tool-facing output formatting (ast_manager.py).

from __future__ import annotations

import importlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tree_sitter import Language, Node, Parser, Tree

logger = logging.getLogger(__name__)

try:
    from tree_sitter import Language as _Language
    from tree_sitter import Parser as _Parser
except ImportError:  # tree-sitter packs are optional; ASTManager degrades to Python-only
    _Language = None
    _Parser = None

_TS_AVAILABLE = _Language is not None

# Skip pathological files; tree-sitter is fast but agent workspaces can hold minified bundles.
_MAX_FILE_BYTES = 2_000_000

# File extension -> language key
_EXT_TO_LANG = {
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".rs": "rust",
    ".go": "go",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
}

# language key -> (module name, attribute returning the TSLanguage capsule)
_LANG_MODULES = {
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "rust": ("tree_sitter_rust", "language"),
    "go": ("tree_sitter_go", "language"),
    "c": ("tree_sitter_c", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
}

_lang_cache: dict[str, Language] = {}
_missing_langs: set[str] = set()
_local_parsers = threading.local()


def _get_parser(key: str, lang: Language) -> Parser | None:
    """Retrieve or create a thread-local parser for the given language."""
    if _Parser is None:
        return None
    cache = getattr(_local_parsers, "cache", None)
    if cache is None:
        cache = {}
        _local_parsers.cache = cache
    parser = cache.get(key)
    if parser is None:
        parser = _Parser(lang)
        cache[key] = parser
    return parser

CLASS_KINDS = frozenset(
    {"class", "struct", "interface", "enum", "trait", "namespace", "module", "type"}
)
FUNC_KINDS = frozenset({"function", "method"})

# language key -> {node_type: symbol kind}
_DEF_NODES: dict[str, dict[str, str]] = {
    "javascript": {
        "function_declaration": "function",
        "generator_function_declaration": "function",
        "class_declaration": "class",
        "method_definition": "method",
        "variable_declarator": "function",  # arrow/function expressions bound to a name
    },
    "typescript": {
        "function_declaration": "function",
        "generator_function_declaration": "function",
        "class_declaration": "class",
        "abstract_class_declaration": "class",
        "interface_declaration": "interface",
        "enum_declaration": "enum",
        "type_alias_declaration": "type",
        "method_definition": "method",
        "variable_declarator": "function",
    },
    "rust": {
        "function_item": "function",
        "struct_item": "struct",
        "enum_item": "enum",
        "union_item": "struct",
        "trait_item": "trait",
        "mod_item": "module",
    },
    "go": {
        "function_declaration": "function",
        "method_declaration": "method",
        "type_spec": "type",
    },
    "c": {
        "function_definition": "function",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "union_specifier": "struct",
    },
    "cpp": {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "union_specifier": "struct",
        "namespace_definition": "namespace",
    },
}
_DEF_NODES["tsx"] = _DEF_NODES["typescript"]

_IMPORT_NODES: dict[str, tuple[str, ...]] = {
    "javascript": ("import_statement",),
    "typescript": ("import_statement",),
    "tsx": ("import_statement",),
    "rust": ("use_declaration",),
    "go": ("import_spec",),
    "c": ("preproc_include",),
    "cpp": ("preproc_include",),
}

_HERITAGE_NODES = frozenset(
    {"class_heritage", "extends_clause", "implements_clause", "base_class_clause"}
)
_IDENT_TYPES = frozenset(
    {"identifier", "field_identifier", "property_identifier", "type_identifier",
     "destructor_name", "operator_name"}
)
_MEMBER_TYPES = frozenset({"member_expression", "field_expression", "selector_expression"})
_SCOPED_TYPES = frozenset(
    {"scoped_identifier", "qualified_identifier", "scoped_type_identifier"}
)
# Node types treated as call sites: (type, field holding the callee)
_CALL_NODES = {
    "call_expression": "function",
    "macro_invocation": "macro",  # rust
}
_INSTANTIATION_NODES = {
    "new_expression": "constructor",
    "struct_expression": "name",  # rust struct literal: Point { ... }
    "composite_literal": "type",  # go struct literal: Server{ ... }
}


@dataclass(frozen=True)
class Symbol:
    """A named definition extracted from a tree-sitter parse. Lines are 1-based."""

    name: str
    kind: str  # see CLASS_KINDS / FUNC_KINDS
    line: int
    end_line: int
    params: str = ""
    container: str = ""  # enclosing class/struct/namespace name, when nested


def available() -> bool:
    """True when the tree-sitter runtime is importable."""
    return _TS_AVAILABLE


def language_key_for(path: Path) -> str | None:
    """Map a path's extension to a language key, or None if unsupported."""
    return _EXT_TO_LANG.get(path.suffix.lower())


def supported_extensions() -> tuple[str, ...]:
    """Extensions whose language packs are actually installed and loadable."""
    if not _TS_AVAILABLE:
        return ()
    exts = {
        ext
        for ext, key in _EXT_TO_LANG.items()
        if key in _lang_cache or _get_language(key) is not None
    }
    return tuple(sorted(exts))


def _get_language(key: str) -> Language | None:
    """Load and cache a TSLanguage; return None (once-logged) if its pack is missing."""
    if _Language is None:
        return None
    if key in _lang_cache:
        return _lang_cache[key]
    if key in _missing_langs:
        return None
    module_name, attr = _LANG_MODULES[key]
    try:
        module = importlib.import_module(module_name)
        capsule: object = getattr(module, attr)()
        lang = _Language(capsule)
    except Exception as e:
        logger.debug(f"tree-sitter language '{key}' unavailable: {e}")
        _missing_langs.add(key)
        return None
    _lang_cache[key] = lang
    return lang


def parse_file(path: Path) -> tuple[Tree, bytes] | None:
    """Parse a source file with tree-sitter. Returns (tree, source_bytes) or None."""
    if _Parser is None:
        return None
    key = language_key_for(path)
    if key is None:
        return None
    lang = _get_language(key)
    if lang is None:
        return None
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            return None
        source = path.read_bytes()
    except OSError:
        return None
    try:
        parser = _get_parser(key, lang)
        if parser is None:
            return None
        return parser.parse(source), source
    except Exception as e:
        logger.debug(f"tree-sitter failed to parse {path}: {e}")
        return None


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _c_declarator_name(node: Node | None) -> str | None:
    """Walk a C/C++ declarator chain down to the declared identifier."""
    while node is not None:
        if node.type in _IDENT_TYPES:
            return _text(node)
        if node.type in _SCOPED_TYPES:
            node = node.child_by_field_name("name")
            continue
        node = node.child_by_field_name("declarator")
    return None


def _def_name(node: Node, lang_key: str, node_type: str) -> str | None:
    if lang_key in ("c", "cpp") and node_type == "function_definition":
        return _c_declarator_name(node.child_by_field_name("declarator"))
    name_node = node.child_by_field_name("name")
    return _text(name_node) if name_node is not None else None


def _params_text(node: Node) -> str:
    # If variable_declarator, parameters live on its value (arrow_function, function_expression)
    target = node
    if node.type == "variable_declarator":
        val = node.child_by_field_name("value")
        if val is not None:
            target = val

    params = target.child_by_field_name("parameters") or target.child_by_field_name("parameter")
    decl = target.child_by_field_name("declarator")  # C/C++: params live under the declarator
    while params is None and decl is not None:
        params = decl.child_by_field_name("parameters") or decl.child_by_field_name("parameter")
        decl = decl.child_by_field_name("declarator")
    if params is None:
        return ""
    text = " ".join(_text(params).split())
    if not text.startswith("(") and not text.endswith(")"):
        text = f"({text})"
    return text if len(text) <= 80 else text[:77] + "..."


def _go_receiver_type(rec_node: Node | None) -> str:
    """Extract the type name from a Go method receiver clause (e.g. '(s *Server)' -> 'Server')."""
    if rec_node is None:
        return ""
    for child in _walk(rec_node):
        if child.type == "type_identifier":
            return _text(child)
    return ""


def _is_variable_declarator_func(node: Node) -> bool:
    """Return True when a JS/TS variable_declarator binds a function value."""
    value = node.child_by_field_name("value")
    return value is not None and value.type in (
        "arrow_function",
        "function_expression",
        "generator_function",
    )


def extract_definitions(tree: Tree, lang_key: str) -> list[Symbol]:
    """All named definitions (functions, classes, methods, types) in document order."""
    spec = _DEF_NODES.get(lang_key)
    if not spec:
        return []
    out: list[Symbol] = []
    stack = [(tree.root_node, "")]
    while stack:
        node, container = stack.pop()
        kind = spec.get(node.type)
        if kind:
            # C-family: struct/enum/union without a body is a use, not a definition.
            if lang_key in ("c", "cpp") and kind in CLASS_KINDS:
                if node.child_by_field_name("body") is None:
                    kind = None
            # JS/TS: variable_declarator only counts when bound to a function value.
            if node.type == "variable_declarator" and not _is_variable_declarator_func(node):
                kind = None
        child_container = container
        # Rust: `impl Point { ... }` or `impl Trait for Point` sets enclosing container to Point
        if lang_key == "rust" and node.type == "impl_item":
            type_node = node.child_by_field_name("type")
            if type_node is not None:
                child_container = _text(type_node)

        if kind:
            name = _def_name(node, lang_key, node.type)
            if name:
                sym_container = container
                if lang_key == "go" and node.type == "method_declaration":
                    rec_type = _go_receiver_type(node.child_by_field_name("receiver"))
                    if rec_type:
                        sym_container = rec_type
                out.append(
                    Symbol(
                        name=name,
                        kind=kind,
                        line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        params=_params_text(node),
                        container=sym_container,
                    )
                )
                if kind in CLASS_KINDS:
                    child_container = name
        stack.extend((child, child_container) for child in reversed(node.children))
    out.sort(key=lambda s: s.line)
    return out


def _resolve_callee(node: Node | None) -> tuple[str, bool] | None:
    """Reduce a call target node to (name, is_method)."""
    if node is None:
        return None
    if node.type in _IDENT_TYPES:
        return _text(node), False
    if node.type in _MEMBER_TYPES:
        for field_name in ("property", "field", "attribute", "name"):
            sub = node.child_by_field_name(field_name)
            if sub is not None and sub.type in _IDENT_TYPES:
                return _text(sub), True
        for child in reversed(node.named_children):
            if child.type in _IDENT_TYPES:
                return _text(child), True
        return None
    if node.type in _SCOPED_TYPES:
        name = node.child_by_field_name("name")
        if name is not None:
            return _text(name), True
        for child in reversed(node.named_children):
            if child.type in _IDENT_TYPES:
                return _text(child), True
    return None



def extract_imports(tree: Tree, lang_key: str) -> list[str]:
    """Module paths imported by the file (quotes stripped), in document order."""
    types = _IMPORT_NODES.get(lang_key)
    if not types:
        return []
    out: list[str] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type in types:
            target = (
                node.child_by_field_name("source")
                or node.child_by_field_name("path")
                or node.child_by_field_name("argument")
            )
            raw = _text(target if target is not None else node)
            out.append(raw.strip("'\"`"))
        stack.extend(node.children)
    return out



def _walk(node: Node):
    """Iterative pre-order traversal yielding the node and all descendants."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def extract_function_references(
    tree: Tree, lang_key: str, func_name: str
) -> list[tuple[str, int, str]]:
    """Single-pass extraction of all definition and call sites for func_name.

    Returns tuples of (kind, line, display_detail) where kind is 'DEF' or 'CALL'.
    """
    defs: list[tuple[str, int, str]] = []
    calls: list[tuple[str, int, str]] = []
    spec = _DEF_NODES.get(lang_key, {})

    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        ntype = node.type

        # 1. Definitions
        kind = spec.get(ntype)
        if kind in FUNC_KINDS:
            if ntype == "variable_declarator":
                val = node.child_by_field_name("value")
                if val is None or val.type not in (
                    "arrow_function",
                    "function_expression",
                    "generator_function",
                ):
                    kind = None
            if kind:
                name = _def_name(node, lang_key, ntype)
                if name == func_name:
                    defs.append(("DEF", node.start_point[0] + 1, f"{func_name}(...)"))

        # 2. Call sites
        call_field = _CALL_NODES.get(ntype)
        if call_field:
            resolved = _resolve_callee(node.child_by_field_name(call_field))
            if resolved and resolved[0] == func_name:
                prefix = "obj." if resolved[1] else ""
                calls.append(("CALL", node.start_point[0] + 1, f"{prefix}{func_name}(...)"))

        stack.extend(node.children)

    return defs + calls


def extract_class_references(
    tree: Tree, lang_key: str, class_name: str
) -> list[tuple[str, int, str]]:
    """Single-pass extraction of definitions, inheritance, and instantiations for class_name.

    Returns tuples of (kind, line, display_detail).
    """
    defs: list[tuple[str, int, str]] = []
    inherits: list[tuple[str, int, str]] = []
    instantiates: list[tuple[str, int, str]] = []
    spec = _DEF_NODES.get(lang_key, {})

    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        ntype = node.type

        # 1. Definitions & inheritance
        if spec.get(ntype) in CLASS_KINDS:
            if lang_key not in ("c", "cpp") or node.child_by_field_name("body") is not None:
                name = _def_name(node, lang_key, ntype)
                if name == class_name:
                    defs.append(("DEF", node.start_point[0] + 1, f"class {class_name}"))
                if name:
                    for child in node.children:
                        if child.type in _HERITAGE_NODES:
                            inherits.extend(
                                ("INHERIT", node.start_point[0] + 1, f"class {name}({class_name})")
                                for ident in _walk(child)
                                if (
                                    ident.type in ("identifier", "type_identifier")
                                    and _text(ident) == class_name
                                )
                            )

        # Rust trait implementation: `impl Trait for Type`
        if lang_key == "rust" and ntype == "impl_item":
            trait = node.child_by_field_name("trait")
            typ = node.child_by_field_name("type")
            if trait is not None and typ is not None and _text(trait) == class_name:
                inherits.append(("INHERIT", node.start_point[0] + 1, f"class {_text(typ)}({class_name})"))

        # 2. Instantiations
        inst_field = _INSTANTIATION_NODES.get(ntype)
        if inst_field:
            target = node.child_by_field_name(inst_field)
            resolved = _resolve_callee(target)
            if resolved and resolved[0] == class_name:
                instantiates.append(("INSTANTIATE", node.start_point[0] + 1, f"{class_name}(...)"))

        # 3. Direct constructor calls
        call_field = _CALL_NODES.get(ntype)
        if call_field:
            target = node.child_by_field_name(call_field)
            resolved = _resolve_callee(target)
            if resolved and resolved[0] == class_name and not resolved[1]:
                instantiates.append(("INSTANTIATE", node.start_point[0] + 1, f"{class_name}(...)"))

        stack.extend(node.children)

    return defs + inherits + instantiates


def parse_source(source: str | bytes, lang_key: str) -> tuple[Tree, bytes] | None:
    """Parse source string or bytes with tree-sitter. Returns (tree, source_bytes) or None."""
    if _Parser is None:
        return None
    lang = _get_language(lang_key)
    if lang is None:
        return None
    source_bytes = source.encode("utf-8") if isinstance(source, str) else source
    if len(source_bytes) > _MAX_FILE_BYTES:
        return None
    try:
        parser = _get_parser(lang_key, lang)
        if parser is None:
            return None
        return parser.parse(source_bytes), source_bytes
    except Exception as e:
        logger.debug(f"tree-sitter failed to parse source for '{lang_key}': {e}")
        return None


def find_syntax_errors(tree: Tree, source_bytes: bytes) -> list[tuple[int, int, str, str]]:
    """Traverse tree-sitter AST iteratively via TreeCursor to extract syntax errors and missing tokens.

    Uses `tree.walk()` (`TreeCursor`) rather than materializing `.children` lists on deep ASTs:
    chained `Node.children` wrappers in `py-tree-sitter` lack CPython trashcan protection and
    overflow the C stack during `tp_dealloc` when garbage-collecting deeply nested trees.

    Returns a list of (line_1based, col_0based, message, snippet) tuples.
    """
    if not getattr(tree.root_node, "has_error", False):
        return []

    lines = source_bytes.splitlines()
    errors: list[tuple[int, int, str, str]] = []

    def _point_coords(node: Node) -> tuple[int, int]:
        pt = node.start_point
        # Index `tree_sitter.Point` as a tuple first: py-tree-sitter 0.26 `Point.row`/`Point.column`
        # `PyMemberDef` offsets read invalid memory for non-cached integers (>= 257).
        if isinstance(pt, tuple) and len(pt) >= 2:
            return pt[0], pt[1]
        return getattr(pt, "row", 0), getattr(pt, "column", 0)

    def _record_error(node: Node) -> bool:
        if getattr(node, "is_missing", False):
            row, col = _point_coords(node)
            snippet = lines[row].decode("utf-8", errors="replace").strip() if 0 <= row < len(lines) else ""
            errors.append((row + 1, col, f"Missing expected token: {node.type}", snippet))
            return True

        if getattr(node, "is_error", False) or node.type == "ERROR":
            row, col = _point_coords(node)
            snippet = lines[row].decode("utf-8", errors="replace").strip() if 0 <= row < len(lines) else ""
            raw_text = _text(node).strip()
            msg = f"Syntax error near: {raw_text[:40]!r}" if raw_text else "Syntax error"
            errors.append((row + 1, col, msg, snippet))
            return True

        return False

    walk_fn = getattr(tree, "walk", None)
    if callable(walk_fn):
        cursor = walk_fn()
        visited_children = False
        while True:
            if not visited_children:
                cur_node = cursor.node
                if cur_node is None or _record_error(cur_node):
                    visited_children = True
                elif getattr(cur_node, "has_error", True) and cursor.goto_first_child():
                    continue
                else:
                    visited_children = True
            if cursor.goto_next_sibling():
                visited_children = False
            elif not cursor.goto_parent():
                break
        return errors

    stack: list[Node] = [tree.root_node]
    while stack:
        node = stack.pop()
        if _record_error(node):
            continue
        stack.extend(
            child
            for child in reversed(node.children)
            if getattr(child, "has_error", True)
        )

    return errors


def extract_heritage(tree: Tree, lang_key: str) -> list[tuple[str, str, int]]:
    """Extract class/struct inheritance relationships as (child_name, parent_name, line)."""
    spec = _DEF_NODES.get(lang_key)
    if not spec:
        return []
    inherits: list[tuple[str, str, int]] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        ntype = node.type
        if spec.get(ntype) in CLASS_KINDS:
            if lang_key not in ("c", "cpp") or node.child_by_field_name("body") is not None:
                name = _def_name(node, lang_key, ntype)
                if name:
                    for child in node.children:
                        if child.type in _HERITAGE_NODES:
                            inherits.extend(
                                (name, _text(ident), node.start_point[0] + 1)
                                for ident in _walk(child)
                                if ident.type in ("identifier", "type_identifier")
                            )
        if lang_key == "rust" and ntype == "impl_item":
            trait = node.child_by_field_name("trait")
            typ = node.child_by_field_name("type")
            if trait is not None and typ is not None:
                inherits.append((_text(typ), _text(trait), node.start_point[0] + 1))
        stack.extend(reversed(node.children))
    return inherits


def extract_calls(tree: Tree, lang_key: str) -> list[tuple[str, str, int]]:
    """Extract call and instantiation relationships as (caller_name, callee_name, line)."""
    spec = _DEF_NODES.get(lang_key)
    if not spec:
        return []
    calls: list[tuple[str, str, int]] = []
    stack: list[tuple[Node, str]] = [(tree.root_node, "")]
    while stack:
        node, current_fn = stack.pop()
        ntype = node.type
        kind = spec.get(ntype)
        fn_name = current_fn
        if kind in FUNC_KINDS and (
            ntype != "variable_declarator" or _is_variable_declarator_func(node)
        ):
            name = _def_name(node, lang_key, ntype)
            if name:
                fn_name = name

        call_field = _CALL_NODES.get(ntype)
        if call_field and fn_name:
            target = node.child_by_field_name(call_field)
            resolved = _resolve_callee(target)
            if resolved:
                callee_name, _ = resolved
                calls.append((fn_name, callee_name, node.start_point[0] + 1))

        inst_field = _INSTANTIATION_NODES.get(ntype)
        if inst_field and fn_name:
            target = node.child_by_field_name(inst_field)
            resolved = _resolve_callee(target)
            if resolved:
                callee_name, _ = resolved
                calls.append((fn_name, callee_name, node.start_point[0] + 1))

        stack.extend((child, fn_name) for child in reversed(node.children))
    return calls

