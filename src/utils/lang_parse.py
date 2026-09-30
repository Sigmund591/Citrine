# Citrine v0.5.0
# src/utils/lang_parse.py
# Purpose: Optional tree-sitter parsing for non-Python languages (JS/TS/Rust/Go/C/C++).
# Owns: tree-sitter language registry, parser lifecycle, generic symbol/call/import extraction.
# Does NOT own: Python parsing (stdlib `ast` in file_utils.py), tool-facing output formatting
#   (src/tools/code_intelligence.py).

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tree_sitter import Language, Node, Tree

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
        parser = _Parser(lang)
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
            if node.type == "variable_declarator":
                value = node.child_by_field_name("value")
                if value is None or value.type not in (
                    "arrow_function",
                    "function_expression",
                    "generator_function",
                ):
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


def extract_calls(tree: Tree, lang_key: str) -> list[tuple[str, int, bool]]:
    """All call sites as (callee_name, line, is_method), in document order."""
    out: list[tuple[str, int, bool]] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        field_name = _CALL_NODES.get(node.type)
        if field_name:
            resolved = _resolve_callee(node.child_by_field_name(field_name))
            if resolved:
                out.append((resolved[0], node.start_point[0] + 1, resolved[1]))
        stack.extend(node.children)
    out.sort(key=lambda c: c[1])
    return out


def extract_instantiations(tree: Tree, lang_key: str) -> list[tuple[str, int]]:
    """All class/struct instantiation sites as (class_name, line), in document order."""
    out: list[tuple[str, int]] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        field_name = _INSTANTIATION_NODES.get(node.type)
        if field_name:
            target = node.child_by_field_name(field_name)
            resolved = _resolve_callee(target)
            if resolved:
                out.append((resolved[0], node.start_point[0] + 1))
        stack.extend(node.children)
    out.sort(key=lambda c: c[1])
    return out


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


def extract_heritage(tree: Tree, lang_key: str) -> list[tuple[str, str, int]]:
    """Inheritance edges as (child_name, parent_name, line)."""
    out: list[tuple[str, str, int]] = []
    spec = _DEF_NODES.get(lang_key, {})
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if spec.get(node.type) in CLASS_KINDS:
            name = _def_name(node, lang_key, node.type)
            if name:
                for child in node.children:
                    if child.type in _HERITAGE_NODES:
                        out.extend(
                            (name, _text(ident), node.start_point[0] + 1)
                            for ident in _walk(child)
                            if ident.type in ("identifier", "type_identifier")
                        )
        # Rust: `impl Trait for Type` is an inheritance-style edge.
        if lang_key == "rust" and node.type == "impl_item":
            trait = node.child_by_field_name("trait")
            typ = node.child_by_field_name("type")
            if trait is not None and typ is not None:
                out.append((_text(typ), _text(trait), node.start_point[0] + 1))
        stack.extend(node.children)
    return out


def _walk(node: Node):
    """Iterative pre-order traversal yielding the node and all descendants."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))
