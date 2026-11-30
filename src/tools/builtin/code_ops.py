# Citrine
# src/tools/builtin/code_ops.py
# Purpose: Built-in tools for code structure analysis and file operations.
#          Sole tool exposure point for `check_syntax` and `get_symbol_graph`.

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Annotated

from pydantic import Field

from src.tools.registry import toolbox
from src.tools.subprocess_utils import run_async_subprocess
from src.tools.workspace_context import get_executor

try:
    from src.intelligence import AST_DISABLED_NOTICE
except ImportError:
    AST_DISABLED_NOTICE = (
        "[TOOL DISABLED] AST code intelligence requires tree-sitter. "
        "Install via: pip install citrine[intelligence]"
    )


def _get_ast_manager():
    executor = get_executor()
    return getattr(executor, "ast_manager", None)


def _resolve_rel_file_path(path: str, *, allow_missing: bool = False) -> str:
    """Resolve a file via WorkspaceContext and return its normalized workspace-relative path."""
    executor = get_executor()
    try:
        resolved = executor.resolve_file(path)
    except FileNotFoundError:
        if not allow_missing:
            raise
        if hasattr(executor, "_resolve_path") and callable(executor._resolve_path):
            try:
                resolved = executor._resolve_path(path)
            except Exception:
                return path
        else:
            return path
    try:
        return str(resolved.relative_to(executor.workspace_root))
    except Exception:
        return path


def _resolve_tool_binary(binary_name: str) -> str | None:
    """Resolve executable from active runtime venv, workspace .venv, or system PATH."""
    exe_dir = Path(sys.executable).parent
    bin_in_exe = exe_dir / binary_name
    if bin_in_exe.is_file() and os.access(bin_in_exe, os.X_OK):
        return str(bin_in_exe)

    try:
        executor = get_executor()
        ws_root = getattr(executor, "workspace_root", None)
        if ws_root:
            ws_bin = Path(ws_root) / ".venv" / "bin" / binary_name
            if ws_bin.is_file() and os.access(ws_bin, os.X_OK):
                return str(ws_bin)
    except Exception:
        pass

    found = shutil.which(binary_name)
    if found:
        return found

    return None


@toolbox.tool(
    name="get_project_outline",
    description=(
        "Return a structural map of classes and functions across the project or a target directory "
        "(Python, JavaScript, TypeScript, Rust, Go, C/C++)."
    ),
)
async def get_project_outline(
    target_dir: Annotated[
        str,
        Field(
            description="Optional workspace-relative directory to scope the outline (default is project root).",
            default="",
        ),
    ] = "",
) -> str:
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.get_project_outline, target_dir)


@toolbox.tool(
    name="find_function_references",
    description="Search the codebase for definitions and calls of a specific function.",
)
async def find_function_references(
    func_name: Annotated[str, Field(description="Function name to locate.")],
) -> str:
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.find_function_references, func_name)


@toolbox.tool(
    name="find_class_references",
    description=(
        "Search the codebase for definitions, inheritance, and instantiations of a specific class."
    ),
)
async def find_class_references(
    class_name: Annotated[
        str, Field(description="Class name to locate (definitions and instantiations).")
    ],
) -> str:
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.find_class_references, class_name)


@toolbox.tool(
    name="get_file_outline",
    description=(
        "Get the structural outline (classes, functions, methods, imports) of a source file "
        "(Python, JavaScript, TypeScript, Rust, Go, C/C++)."
    ),
)
async def get_file_outline(
    path: Annotated[
        str, Field(description="Workspace-relative file path to parse for a structural map.")
    ],
) -> str:
    try:
        rel_path = _resolve_rel_file_path(path)
    except FileNotFoundError as e:
        return str(e)
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.get_file_outline, rel_path)


@toolbox.tool(
    name="read_symbol",
    description=(
        "Read the full source code of a specific class or function "
        "(Python, JavaScript, TypeScript, Rust, Go, C/C++)."
    ),
)
async def read_symbol(
    path: Annotated[str, Field(description="Workspace-relative file path.")],
    symbol_name: Annotated[
        str, Field(description="The exact name of the class or function to read.")
    ],
) -> str:
    try:
        rel_path = _resolve_rel_file_path(path)
    except FileNotFoundError as e:
        return str(e)
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.read_symbol, rel_path, symbol_name)


@toolbox.tool(
    name="get_imports",
    description=(
        "Get all modules that the target file imports "
        "(Python, JavaScript, TypeScript, Rust, Go, C/C++)."
    ),
)
async def get_imports(
    path: Annotated[
        str, Field(description="Workspace-relative file path to parse imports for.")
    ],
) -> str:
    try:
        rel_path = _resolve_rel_file_path(path)
    except FileNotFoundError as e:
        return str(e)
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.get_imports, rel_path)


@toolbox.tool(
    name="get_imported_by",
    description="Find all files in the workspace that import the target module.",
)
async def get_imported_by(
    module: Annotated[
        str,
        Field(description="The module name to search for."),
    ],
) -> str:
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    return await asyncio.to_thread(ast_mgr.get_imported_by, module)


@toolbox.tool(
    name="type_check_file",
    description="Run ruff and mypy on a specific file.",
)
async def type_check_file(
    path: Annotated[
        str,
        Field(
            description="Workspace-relative path to a Python file to run mypy and ruff on."
        ),
    ],
) -> str:
    try:
        resolved = get_executor().resolve_file(path)
    except FileNotFoundError as e:
        return str(e)
    output = []
    ruff_bin = _resolve_tool_binary("ruff")
    if not ruff_bin:
        output.append("[ERROR] ruff is not installed or not in PATH.")
    else:
        try:
            returncode, stdout, stderr = await run_async_subprocess(
                [ruff_bin, "check", str(resolved)],
                cwd=str(get_executor().workspace_root),
                timeout=10,
            )
            if returncode != 0:
                output.append(f"--- RUFF LINT ERRORS ---\n{stdout or stderr}")
            else:
                output.append("--- RUFF LINT ERRORS ---\nNo issues found.")
        except FileNotFoundError:
            output.append("[ERROR] ruff is not installed or not in PATH.")

    mypy_bin = _resolve_tool_binary("mypy")
    if not mypy_bin:
        output.append("[ERROR] mypy is not installed or not in PATH.")
    else:
        try:
            returncode, stdout, stderr = await run_async_subprocess(
                [mypy_bin, "--explicit-package-bases", str(resolved)],
                cwd=str(get_executor().workspace_root),
                timeout=20,
            )
            if returncode != 0:
                output.append(f"--- MYPY TYPE ERRORS ---\n{stdout or stderr}")
            else:
                output.append("--- MYPY TYPE ERRORS ---\nNo issues found.")
        except FileNotFoundError:
            output.append("[ERROR] mypy is not installed or not in PATH.")

    return "\n\n".join(output)


@toolbox.tool(
    name="check_syntax",
    description=(
        "Verify source code syntax for Python or tree-sitter supported languages "
        "(JavaScript, TypeScript, Rust, Go, C/C++). Supports checking on-disk files "
        "or in-memory code snippets."
    ),
)
async def check_syntax(
    path: Annotated[
        str,
        Field(description="Workspace-relative file path to verify syntax for."),
    ],
    code: Annotated[
        str,
        Field(
            description="Optional source code snippet to verify instead of reading from disk.",
            default="",
        ),
    ] = "",
) -> str:
    try:
        rel_path = _resolve_rel_file_path(path, allow_missing=bool(code))
    except FileNotFoundError as e:
        return str(e)
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    result = await asyncio.to_thread(ast_mgr.check_syntax, rel_path, code if code else None)
    if result.valid:
        return f"[SYNTAX OK] {result.file_path} ({result.language}) passed syntax verification."

    lines = [
        f"[SYNTAX ERROR] {result.file_path} ({result.language}) has {result.error_count} error(s):"
    ]
    for err in result.errors:
        lines.append(f"  Line {err.line}, Col {err.column}: {err.message}")
        if err.snippet:
            lines.append(f"    {err.snippet}")
    if result.warning:
        lines.append(f"  [WARNING] {result.warning}")
    return "\n".join(lines)


@toolbox.tool(
    name="get_symbol_graph",
    description=(
        "Extract a semantic AST symbol graph showing definitions (classes, functions, methods), "
        "imports, and relationships (containment, inheritance, calls) for a source file "
        "(Python, JavaScript, TypeScript, Rust, Go, C/C++)."
    ),
)
async def get_symbol_graph(
    path: Annotated[
        str,
        Field(description="Workspace-relative file path to construct the symbol graph for."),
    ],
) -> str:
    try:
        rel_path = _resolve_rel_file_path(path)
    except FileNotFoundError as e:
        return str(e)
    ast_mgr = _get_ast_manager()
    if ast_mgr is None:
        return AST_DISABLED_NOTICE
    graph = await asyncio.to_thread(ast_mgr.get_symbol_graph, rel_path)
    if graph.metadata and "error" in graph.metadata:
        return f"[ERROR] {graph.metadata['error']}"

    parts = [f"--- Symbol Graph: {graph.file_path} ({graph.language}) ---"]

    if graph.symbols:
        parts.append(f"\nSymbols ({len(graph.symbols)}):")
        for sym in graph.symbols:
            loc = f"lines {sym.line}-{sym.end_line}"
            container_str = f" in {sym.container}" if sym.container else ""
            params_str = sym.params if sym.params else ""
            parts.append(
                f"  - [{sym.kind}] {sym.name}{params_str}{container_str} ({loc})"
            )

    if graph.imports:
        parts.append(f"\nImports ({len(graph.imports)}):")
        parts.extend(f"  - {imp}" for imp in graph.imports)

    if graph.edges:
        parts.append(f"\nRelationships ({len(graph.edges)}):")
        for edge in graph.edges:
            line_str = f" (line {edge.line})" if edge.line else ""
            parts.append(
                f"  - {edge.source} --[{edge.relation}]--> {edge.target}{line_str}"
            )

    if not graph.symbols and not graph.imports and not graph.edges:
        parts.append("\nNo symbols, imports, or relationships detected.")

    return "\n".join(parts)
