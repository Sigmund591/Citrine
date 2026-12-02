# Citrine
# tests/intelligence/test_ast_manager.py
# Purpose: Multi-language ASTManager test suite (Python stdlib ast, tree-sitter polyglot parsing).

import pytest

from src.intelligence import (
    ASTManager,
    ASTSymbolGraph,
    SymbolEdge,
    SymbolNode,
    SyntaxCheckResult,
    SyntaxErrorDetail,
)
from src.intelligence import tree_sitter_parser as lang_parse

ts_required = pytest.mark.skipif(
    not lang_parse.available(), reason="tree-sitter runtime not installed"
)


def _pack_installed(ext: str) -> bool:
    return ext in lang_parse.supported_extensions()


PY_SOURCE = '''"""Sample module."""


class PyGreeter:
    def greet(self, name):
        return py_helper(name)


def py_helper(name):
    return name.upper()
'''

JS_SOURCE = '''import { helper } from "./helper.js";

export class Greeter {
  greet(name) {
    return helper(name);
  }
}

export function makeGreeter() {
  return new Greeter();
}

export const makeNamespacedGreeter = () => new pkg.Greeter();
export const arrowGreeter = (name, greeting) => `${greeting}, ${name}!`;
export const arrowSingle = x => x * 2;
'''

RS_SOURCE = '''use std::fmt;

pub struct Point {
    x: i32,
}

impl Point {
    pub fn new(x: i32) -> Self {
        Point { x }
    }
}

pub fn distance(a: &Point) -> i32 {
    a.x
}

fn main() {
    let p = Point::new(1);
    let p2 = Point { x: 2 };
    let _ = distance(&p);
}
'''

GO_SOURCE = '''package main

import "fmt"

type Server struct {
	port int
}

func (s *Server) Start() {
	fmt.Println("go")
}

func NewServer() *Server {
	return &Server{}
}
'''


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "mod.py").write_text(PY_SOURCE)
    (tmp_path / "app.js").write_text(JS_SOURCE)
    (tmp_path / "lib.rs").write_text(RS_SOURCE)
    (tmp_path / "main.go").write_text(GO_SOURCE)
    return tmp_path


def test_python_outline_still_works(workspace):
    outline = ASTManager(workspace).get_file_outline("mod.py")
    assert "CLASS PyGreeter" in outline
    assert "def greet" in outline
    assert "FUNCTION py_helper" in outline


@ts_required
def test_project_outline_includes_all_languages(workspace):
    outline = ASTManager(workspace).get_project_outline()
    assert "FUNC: py_helper" in outline
    if _pack_installed(".js"):
        assert "FILE: app.js" in outline
        assert "CLASS: Greeter" in outline
        assert "FUNC: makeGreeter()" in outline
        assert "FUNC: arrowGreeter(name, greeting)" in outline
        assert "FUNC: arrowSingle(x)" in outline
    if _pack_installed(".rs"):
        assert "CLASS: Point" in outline
        assert "FUNC: distance(a: &Point)" in outline
    if _pack_installed(".go"):
        assert "FUNC: NewServer()" in outline


@ts_required
def test_file_outline_javascript(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    outline = ASTManager(workspace).get_file_outline("app.js")
    assert "IMPORTS: ./helper.js" in outline
    assert "CLASS Greeter (Line 3):" in outline
    assert "- method greet(name) (Line 4)" in outline
    assert "FUNCTION makeGreeter() (Line 9):" in outline
    assert "FUNCTION arrowGreeter(name, greeting) (Line 14):" in outline
    assert "FUNCTION arrowSingle(x) (Line 15):" in outline


@ts_required
def test_file_outline_rust(workspace):
    if not _pack_installed(".rs"):
        pytest.skip("tree-sitter-rust not installed")
    outline = ASTManager(workspace).get_file_outline("lib.rs")
    assert "STRUCT Point" in outline
    assert "- method new(x: i32) (Line 8)" in outline
    assert "FUNCTION distance(a: &Point)" in outline


@ts_required
def test_file_outline_go(workspace):
    if not _pack_installed(".go"):
        pytest.skip("tree-sitter-go not installed")
    outline = ASTManager(workspace).get_file_outline("main.go")
    assert "TYPE Server" in outline
    assert "- method Start() (Line 9)" in outline


@ts_required
def test_read_symbol_go(workspace):
    if not _pack_installed(".go"):
        pytest.skip("tree-sitter-go not installed")
    result = ASTManager(workspace).read_symbol("main.go", "Start")
    assert "(Symbol: Start, Lines 9-11)" in result
    assert "func (s *Server) Start()" in result


@ts_required
def test_find_function_references_rust(workspace):
    if not _pack_installed(".rs"):
        pytest.skip("tree-sitter-rust not installed")
    refs = ASTManager(workspace).find_function_references("distance")
    assert "[DEF] Line 13: distance(...)" in refs
    assert "[CALL] Line 20: distance(...)" in refs


@ts_required
def test_find_class_references_javascript(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    refs = ASTManager(workspace).find_class_references("Greeter")
    assert "[DEF] Line 3: class Greeter" in refs
    # Direct instantiation `new Greeter()`
    assert "[INSTANTIATE] Line 10: Greeter(...)" in refs
    # Namespaced instantiation `new pkg.Greeter()`
    assert "[INSTANTIATE] Line 13: Greeter(...)" in refs


@ts_required
def test_find_class_references_rust(workspace):
    if not _pack_installed(".rs"):
        pytest.skip("tree-sitter-rust not installed")
    refs = ASTManager(workspace).find_class_references("Point")
    assert "[DEF] Line 3: class Point" in refs
    # struct_expression inside new() and inside main()
    assert "[INSTANTIATE] Line 9: Point(...)" in refs
    assert "[INSTANTIATE] Line 19: Point(...)" in refs


@ts_required
def test_find_class_references_go(workspace):
    if not _pack_installed(".go"):
        pytest.skip("tree-sitter-go not installed")
    refs = ASTManager(workspace).find_class_references("Server")
    assert "[DEF] Line 5: class Server" in refs
    # composite_literal inside NewServer()
    assert "[INSTANTIATE] Line 14: Server(...)" in refs


@ts_required
def test_get_imports_non_python(workspace):
    if not _pack_installed(".go"):
        pytest.skip("tree-sitter-go not installed")
    assert ASTManager(workspace).get_imports("main.go") == "fmt"


@ts_required
def test_get_imported_by_non_python(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    # Exact match
    assert "app.js" in ASTManager(workspace).get_imported_by("./helper.js")
    # File name without leading ./
    assert "app.js" in ASTManager(workspace).get_imported_by("helper.js")
    # Module stem without extension
    assert "app.js" in ASTManager(workspace).get_imported_by("helper")


@ts_required
def test_get_imported_by_no_false_positives(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    # Short strings that happen to be substrings must NOT match
    assert "No files import 'os'." in ASTManager(workspace).get_imported_by("os")
    assert "No files import 'app'." in ASTManager(workspace).get_imported_by("app")
    assert "No files import 'help'." in ASTManager(workspace).get_imported_by("help")


def test_sandboxing_escapes_prevented(workspace):
    mgr = ASTManager(workspace)
    err_py = mgr._parse_file("../outside.py")[2]
    assert err_py is not None and "escapes workspace" in err_py
    err_lang = mgr._parse_lang_file("../outside.js")[3]
    assert err_lang is not None and "escapes workspace" in err_lang


def test_graceful_error_for_unknown_symbol(workspace):
    result = ASTManager(workspace).read_symbol("mod.py", "MissingSymbol")
    assert result == "Error: Symbol 'MissingSymbol' not found in mod.py."


def test_project_outline_scoping_to_target_dir(workspace):
    sub = workspace / "sub"
    sub.mkdir()
    (sub / "nested.py").write_text("def nested_func():\n    pass\n")

    mgr = ASTManager(workspace)
    scoped_out = mgr.get_project_outline("sub")
    assert "FILE: sub/nested.py" in scoped_out
    assert "FUNC: nested_func()" in scoped_out
    assert "FILE: mod.py" not in scoped_out

    # Path escape denied
    escape_err = mgr.get_project_outline("../outside")
    assert "[ERROR] Access denied" in escape_err

    # Nonexistent directory
    missing_err = mgr.get_project_outline("nonexistent_dir")
    assert "[ERROR] Directory not found" in missing_err


def test_project_outline_middle_truncation(tmp_path):
    # Generate 150 python files to exceed the 8k character limit
    for i in range(150):
        (tmp_path / f"module_{i:03d}.py").write_text(
            f"class ModuleClass{i:03d}:\n    pass\n\ndef module_func_{i:03d}():\n    return {i}\n"
        )

    mgr = ASTManager(tmp_path)
    outline = mgr.get_project_outline()

    assert len(outline) <= 8000
    assert "<system_notice>" in outline
    assert "TRUNCATED" in outline
    assert "FILE: module_000.py" in outline
    assert "FILE: module_149.py" in outline


@ts_required
def test_find_class_references_inheritance(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    (workspace / "sub.js").write_text(
        "export class SpecialGreeter extends Greeter {}\n", encoding="utf-8"
    )
    refs = ASTManager(workspace).find_class_references("Greeter")
    assert "[INHERIT] Line 1: class SpecialGreeter(Greeter)" in refs


def test_syntax_check_python_valid(workspace):
    mgr = ASTManager(workspace)
    res = mgr.check_syntax("mod.py")
    assert isinstance(res, SyntaxCheckResult)
    assert res.valid is True
    assert res.language == "python"
    assert res.file_path == "mod.py"
    assert res.errors == []
    assert res.error_count == 0


def test_syntax_check_python_invalid(workspace):
    (workspace / "broken.py").write_text("def unclosed_func(:\n    pass\n")
    mgr = ASTManager(workspace)
    res = mgr.check_syntax("broken.py")
    assert res.valid is False
    assert res.language == "python"
    assert res.error_count == 1
    err = res.errors[0]
    assert isinstance(err, SyntaxErrorDetail)
    assert err.line == 1
    assert "invalid syntax" in err.message.lower() or "expected" in err.message.lower()
    assert err.snippet == "def unclosed_func(:"


def test_syntax_check_in_memory_code(workspace):
    mgr = ASTManager(workspace)
    res = mgr.check_syntax("snippet.py", code="x = 1 + 2\n")
    assert res.valid is True
    assert res.language == "python"

    bad_res = mgr.check_syntax("snippet.py", code="x = [1, 2,\n")
    assert bad_res.valid is False
    assert bad_res.error_count >= 1


@ts_required
def test_syntax_check_javascript_valid(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    mgr = ASTManager(workspace)
    res = mgr.check_syntax("app.js")
    assert res.valid is True
    assert res.language == "javascript"
    assert res.error_count == 0


@ts_required
def test_syntax_check_javascript_invalid(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    (workspace / "bad.js").write_text("function bad( { return 1;\n")
    mgr = ASTManager(workspace)
    res = mgr.check_syntax("bad.js")
    assert res.valid is False
    assert res.language == "javascript"
    assert res.error_count >= 1
    assert res.errors[0].line >= 1


def test_syntax_check_sandboxing_and_missing(workspace):
    mgr = ASTManager(workspace)
    res_escape = mgr.check_syntax("../outside.py")
    assert res_escape.valid is False
    assert "escapes workspace" in res_escape.errors[0].message

    res_missing = mgr.check_syntax("nonexistent.py")
    assert res_missing.valid is False
    assert "File not found" in res_missing.errors[0].message


def test_symbol_graph_python(workspace):
    mgr = ASTManager(workspace)
    graph = mgr.get_symbol_graph("mod.py")
    assert isinstance(graph, ASTSymbolGraph)
    assert graph.language == "python"
    assert graph.file_path == "mod.py"

    # Classes and functions
    classes = graph.get_classes()
    assert len(classes) == 1
    assert isinstance(classes[0], SymbolNode)
    assert classes[0].name == "PyGreeter"
    assert classes[0].kind == "class"

    functions = graph.get_functions()
    names = {f.name for f in functions}
    assert "greet" in names
    assert "py_helper" in names

    # Containment edge
    containment_edges = [e for e in graph.edges if e.relation == "contains"]
    assert len(containment_edges) > 0
    assert isinstance(containment_edges[0], SymbolEdge)
    assert any(e.source == "PyGreeter" and e.target == "greet" for e in containment_edges)

    # Call edge
    call_edges = [e for e in graph.edges if e.relation == "calls"]
    assert any(e.source == "greet" and e.target == "py_helper" for e in call_edges)

    # Serialization roundtrip
    data = graph.to_dict()
    assert isinstance(data, dict)
    reloaded = ASTSymbolGraph.model_validate(data)
    assert reloaded == graph


@ts_required
def test_symbol_graph_javascript(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    mgr = ASTManager(workspace)
    graph = mgr.get_symbol_graph("app.js")
    assert graph.language == "javascript"
    assert any(sym.name == "Greeter" and sym.kind == "class" for sym in graph.symbols)
    assert any(sym.name == "makeGreeter" and sym.kind == "function" for sym in graph.symbols)
    assert any(imp == "./helper.js" for imp in graph.imports)

    # Containment
    assert any(e.source == "Greeter" and e.target == "greet" and e.relation == "contains" for e in graph.edges)
    # Calls
    assert any(e.source == "greet" and e.target == "helper" and e.relation == "calls" for e in graph.edges)
    assert any(e.source == "makeGreeter" and e.target == "Greeter" and e.relation == "calls" for e in graph.edges)


@ts_required
def test_symbol_graph_inheritance(workspace):
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")
    (workspace / "sub.js").write_text(
        "export class SpecialGreeter extends Greeter {}\n", encoding="utf-8"
    )
    mgr = ASTManager(workspace)
    graph = mgr.get_symbol_graph("sub.js")
    inherit_edges = [e for e in graph.edges if e.relation == "inherits"]
    assert any(e.source == "SpecialGreeter" and e.target == "Greeter" for e in inherit_edges)


def test_intelligence_facade_exports():
    from src import intelligence

    assert hasattr(intelligence, "ASTSymbolGraph")
    assert hasattr(intelligence, "SyntaxCheckResult")
    assert hasattr(intelligence, "SyntaxErrorDetail")
    assert hasattr(intelligence, "SymbolNode")
    assert hasattr(intelligence, "SymbolEdge")
    assert hasattr(intelligence, "ASTManager")


def test_python_outline_includes_async_functions_and_methods(tmp_path):
    """get_file_outline must include both async class methods and top-level async functions."""
    (tmp_path / "async_mod.py").write_text(
        "class Worker:\n"
        "    async def run_async(self, task_id: str) -> None:\n"
        "        pass\n\n"
        "async def top_level_async(flag: bool) -> int:\n"
        "    return 1\n",
        encoding="utf-8",
    )
    outline = ASTManager(tmp_path).get_file_outline("async_mod.py")
    assert "CLASS Worker" in outline
    assert "def run_async(self, task_id)" in outline
    assert "FUNCTION top_level_async(flag)" in outline


@ts_required
def test_deep_js_syntax_errors_no_recursion_error_and_call_attribution(tmp_path):
    """find_syntax_errors must handle deep ASTs iteratively and extract_calls must ignore non-function consts."""
    if not _pack_installed(".js"):
        pytest.skip("tree-sitter-javascript not installed")

    from src.intelligence import tree_sitter_parser as tsp

    for deep_code in (
        "const total = " + ("(" * 1500) + "1" + (")" * 1499) + ";\n",
        "const total = " + ("1 + " * 1500) + ";\n",
    ):
        parsed = tsp.parse_source(deep_code, "javascript")
        assert parsed is not None
        tree, source_bytes = parsed
        errs = tsp.find_syntax_errors(tree, source_bytes)
        assert len(errs) >= 1

        mgr = ASTManager(tmp_path)
        syntax_res = mgr.check_syntax("deep.js", code=deep_code)
        assert syntax_res.valid is False
        assert len(syntax_res.errors) >= 1
        assert syntax_res.errors[0].column >= 0

    (tmp_path / "calls.js").write_text(
        "const topConst = initConfig();\n"
        "function processOrder(order) {\n"
        "  const subtotal = computeSubtotal(order);\n"
        "  let tax = computeTax(subtotal);\n"
        "  return finalizeOrder(subtotal, tax);\n"
        "}\n",
        encoding="utf-8",
    )
    graph = mgr.get_symbol_graph("calls.js")
    call_edges = {(e.source, e.target) for e in graph.edges if e.relation == "calls"}
    assert ("processOrder", "computeSubtotal") in call_edges
    assert ("processOrder", "computeTax") in call_edges
    assert ("processOrder", "finalizeOrder") in call_edges
    assert not any(src in ("subtotal", "tax", "topConst") for src, _ in call_edges)





