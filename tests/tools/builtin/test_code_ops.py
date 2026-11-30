# Citrine
# tests/tools/builtin/test_code_ops.py
# Purpose: Unit tests for AST code intelligence tools and tree-sitter graceful degradation.

from pathlib import Path
from unittest.mock import patch

import pytest

from src.intelligence import AST_DISABLED_NOTICE
from src.intelligence import tree_sitter_parser as lang_parse
from src.tools.builtin.code_ops import (
    check_syntax,
    find_class_references,
    find_function_references,
    get_file_outline,
    get_imported_by,
    get_imports,
    get_project_outline,
    get_symbol_graph,
    read_symbol,
    type_check_file,
)
from src.tools.workspace_context import WorkspaceContext


@pytest.fixture
def workspace_with_code(tmp_path: Path):
    # Python file
    py_code = (
        'import math\n'
        'from os import path\n\n'
        'class Calculator:\n'
        '    """Math calculator."""\n'
        '    def multiply(self, a, b):\n'
        '        return a * b\n\n'
        'def compute(x, y):\n'
        '    calc = Calculator()\n'
        '    return calc.multiply(x, y)\n'
    )
    (tmp_path / "calc.py").write_text(py_code, encoding="utf-8")

    # Second python file importing calc
    py_main = (
        'import calc\n\n'
        'def run():\n'
        '    return calc.compute(2, 3)\n'
    )
    (tmp_path / "main.py").write_text(py_main, encoding="utf-8")

    # JavaScript file
    js_code = (
        'import { helper } from "./helper.js";\n\n'
        'export class Greeter {\n'
        '    greet(name) {\n'
        '        return `Hello, ${name}`;\n'
        '    }\n'
        '}\n\n'
        'export function makeGreeter() {\n'
        '    return new Greeter();\n'
        '}\n'
    )
    (tmp_path / "greeter.js").write_text(js_code, encoding="utf-8")

    return WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)


@pytest.mark.asyncio
async def test_python_file_outline(workspace_with_code):
    outline = await get_file_outline(path="calc.py")
    assert "CLASS Calculator" in outline
    assert "FUNCTION compute" in outline
    assert "IMPORTS: math, os (1 imports)" in outline


@pytest.mark.asyncio
async def test_python_read_symbol(workspace_with_code):
    sym = await read_symbol(path="calc.py", symbol_name="Calculator")
    assert "class Calculator:" in sym
    assert "def multiply" in sym

    missing = await read_symbol(path="calc.py", symbol_name="NonExistent")
    assert "Symbol 'NonExistent' not found" in missing


@pytest.mark.asyncio
async def test_python_get_imports_and_imported_by(workspace_with_code):
    imports = await get_imports(path="calc.py")
    assert "import math" in imports
    assert "from os import path" in imports

    imported_by = await get_imported_by(module="calc")
    assert "main.py" in imported_by


@pytest.mark.asyncio
async def test_python_project_outline(workspace_with_code):
    outline = await get_project_outline()
    assert "FILE: calc.py" in outline
    assert "CLASS: Calculator" in outline
    assert "FUNC: compute" in outline


@pytest.mark.asyncio
async def test_python_find_references(workspace_with_code):
    func_refs = await find_function_references(func_name="compute")
    assert "FILE: calc.py" in func_refs
    assert "[DEF]" in func_refs
    assert "FILE: main.py" in func_refs
    assert "[CALL]" in func_refs

    class_refs = await find_class_references(class_name="Calculator")
    assert "FILE: calc.py" in class_refs
    assert "[DEF]" in class_refs
    assert "[INSTANTIATE]" in class_refs


@pytest.mark.asyncio
async def test_polyglot_tools_when_tree_sitter_available(workspace_with_code):
    if not lang_parse.available():
        pytest.skip("tree-sitter not installed")

    outline = await get_file_outline(path="greeter.js")
    assert "CLASS Greeter" in outline or "FUNCTION" in outline

    sym = await read_symbol(path="greeter.js", symbol_name="Greeter")
    assert "class Greeter" in sym

    imports = await get_imports(path="greeter.js")
    assert "./helper.js" in imports


@pytest.mark.asyncio
async def test_polyglot_graceful_degradation_when_tree_sitter_missing(workspace_with_code):
    """When tree-sitter is unavailable, non-Python files return AST_DISABLED_NOTICE."""
    with patch.object(lang_parse, "available", return_value=False):
        # 1. get_file_outline on JS degrades cleanly instead of throwing SyntaxError
        outline = await get_file_outline(path="greeter.js")
        assert AST_DISABLED_NOTICE in outline

        # 2. read_symbol on JS degrades cleanly
        sym = await read_symbol(path="greeter.js", symbol_name="Greeter")
        assert AST_DISABLED_NOTICE in sym

        # 3. get_imports on JS degrades cleanly
        imports = await get_imports(path="greeter.js")
        assert AST_DISABLED_NOTICE in imports

        # 4. Python files STILL work perfectly!
        py_outline = await get_file_outline(path="calc.py")
        assert "CLASS Calculator" in py_outline


@pytest.mark.asyncio
async def test_project_outline_degradation_pure_non_python_project(tmp_path: Path):
    """When a project only has JS files and tree-sitter is missing, outline informs user cleanly."""
    js_file = tmp_path / "index.js"
    js_file.write_text("function main() { console.log('hello'); }\n", encoding="utf-8")
    _ = WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)

    with patch.object(lang_parse, "available", return_value=False):
        outline = await get_project_outline()
        assert "[INFO] No Python source files found" in outline
        assert AST_DISABLED_NOTICE in outline


@pytest.mark.asyncio
async def test_all_tools_degrade_when_ast_manager_is_none(workspace_with_code):
    """When executor has no ast_manager, all tools return AST_DISABLED_NOTICE without crashing."""
    workspace_with_code.ast_manager = None

    assert await get_project_outline() == AST_DISABLED_NOTICE
    assert await find_function_references("compute") == AST_DISABLED_NOTICE
    assert await find_class_references("Calculator") == AST_DISABLED_NOTICE
    assert await get_file_outline("calc.py") == AST_DISABLED_NOTICE
    assert await read_symbol("calc.py", "Calculator") == AST_DISABLED_NOTICE
    assert await get_imports("calc.py") == AST_DISABLED_NOTICE
    assert await get_imported_by("calc") == AST_DISABLED_NOTICE
    assert await check_syntax("calc.py") == AST_DISABLED_NOTICE
    assert await get_symbol_graph("calc.py") == AST_DISABLED_NOTICE


@pytest.mark.asyncio
async def test_file_not_found_handling(workspace_with_code):
    assert "not found" in (await get_file_outline("nonexistent.py")).lower()
    assert "not found" in (await read_symbol("nonexistent.py", "foo")).lower()
    assert "not found" in (await get_imports("nonexistent.py")).lower()
    assert "not found" in (await check_syntax("nonexistent.py")).lower()
    assert "not found" in (await get_symbol_graph("nonexistent.py")).lower()


@pytest.mark.asyncio
async def test_check_syntax_tool(workspace_with_code):
    # 1. Valid python file on disk
    res = await check_syntax(path="calc.py")
    assert "[SYNTAX OK]" in res
    assert "calc.py (python) passed syntax verification." in res

    # 2. In-memory valid code snippet
    valid_snippet = "def hello():\n    return 42\n"
    res_snippet = await check_syntax(path="calc.py", code=valid_snippet)
    assert "[SYNTAX OK]" in res_snippet

    # 3. In-memory syntax error snippet
    err_snippet = "def broken(:\n    pass\n"
    res_err = await check_syntax(path="snippet.py", code=err_snippet)
    assert "[SYNTAX ERROR]" in res_err
    assert "has 1 error(s)" in res_err


@pytest.mark.asyncio
async def test_get_symbol_graph_tool(workspace_with_code):
    res = await get_symbol_graph(path="calc.py")
    assert "--- Symbol Graph: calc.py (python) ---" in res
    assert "Symbols (3):" in res
    assert "[class] Calculator" in res
    assert "[method] multiply" in res
    assert "[function] compute" in res
    assert "Imports (2):" in res
    assert "math" in res
    assert "os" in res
    assert "Relationships (" in res
    assert "Calculator --[contains]--> multiply" in res


@pytest.mark.asyncio
async def test_polyglot_syntax_and_symbol_graph(workspace_with_code):
    if not lang_parse.available():
        pytest.skip("tree-sitter not installed")

    res = await check_syntax(path="greeter.js")
    assert "[SYNTAX OK]" in res
    assert "javascript" in res.lower()

    graph = await get_symbol_graph(path="greeter.js")
    assert "--- Symbol Graph: greeter.js (javascript) ---" in graph
    assert "Greeter" in graph


@pytest.mark.asyncio
async def test_type_check_file(workspace_with_code):
    res = await type_check_file(path="calc.py")
    assert "RUFF LINT ERRORS" in res
    assert "MYPY TYPE ERRORS" in res
    assert "No issues found." in res


@pytest.mark.asyncio
async def test_code_ops_accept_workspace_prefixed_paths(workspace_with_code):
    """code_ops tools must pass workspace-normalized relative paths to ASTManager."""
    ws_name = workspace_with_code.workspace_root.name
    prefixed = f"{ws_name}/calc.py"

    outline = await get_file_outline(path=prefixed)
    assert "CLASS Calculator" in outline

    sym = await read_symbol(path=prefixed, symbol_name="Calculator")
    assert "class Calculator:" in sym

    imports = await get_imports(path=prefixed)
    assert "import math" in imports

    syntax = await check_syntax(path=prefixed)
    assert "[SYNTAX OK]" in syntax

    graph = await get_symbol_graph(path=prefixed)
    assert "[class] Calculator" in graph



