# Citrine v0.5.0
# tests/intelligence/test_ast_manager.py
# Purpose: Multi-language ASTManager test suite (Python stdlib ast, tree-sitter polyglot parsing).

import pytest

from src.intelligence import ASTManager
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


