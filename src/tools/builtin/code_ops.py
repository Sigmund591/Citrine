# Citrine v0.2.0
# src/tools/builtin/code_ops.py
# Version: 2
# Purpose: Built-in tools for code structure analysis and file operations.

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated, Any
import asyncio
from src.tools.subprocess_utils import run_async_subprocess
from pathlib import Path


@toolbox.tool(
    name="get_project_outline",
    description="Return a structural map of all classes and functions across the Python project.",
)
async def get_project_outline() -> str:
    return await asyncio.to_thread(get_executor().ast_manager.get_project_outline)


@toolbox.tool(
    name="find_function_references",
    description="Search the codebase for definitions and calls of a specific function.",
)
async def find_function_references(
    func_name: Annotated[str, Field(description="Function name to locate.")],
) -> str:
    return await asyncio.to_thread(get_executor().ast_manager.find_function_references, func_name)


@toolbox.tool(
    name="find_class_references",
    description="Search the codebase for definitions, inheritance, and instantiations of a specific class.",
)
async def find_class_references(
    class_name: Annotated[
        str, Field(description="Class name to locate (definitions and instantiations).")
    ],
) -> str:
    return await asyncio.to_thread(get_executor().ast_manager.find_class_references, class_name)


@toolbox.tool(
    name="get_file_outline",
    description="Get the structural outline (classes, functions, methods) of a Python file.",
)
async def get_file_outline(
    path: Annotated[
        str, Field(description="Workspace-relative file path to parse for an AST map.")
    ],
) -> str:
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        from src.tools.builtin.file_ops import _path_hint
        hint = _path_hint(path)
        return f"[ERROR] File not found: {path}.{hint}"
    return await asyncio.to_thread(get_executor().ast_manager.get_file_outline, path)


@toolbox.tool(
    name="read_symbol",
    description="Read the full source code of a specific class or function.",
)
async def read_symbol(
    path: Annotated[str, Field(description="Workspace-relative file path.")],
    symbol_name: Annotated[
        str, Field(description="The exact name of the class or function to read.")
    ],
) -> str:
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        from src.tools.builtin.file_ops import _path_hint
        hint = _path_hint(path)
        return f"[ERROR] File not found: {path}.{hint}"
    return await asyncio.to_thread(get_executor().ast_manager.read_symbol, path, symbol_name)


@toolbox.tool(
    name="get_imports", description="Get all modules that the target file imports."
)
async def get_imports(
    path: Annotated[
        str, Field(description="Workspace-relative file path to parse imports for.")
    ],
) -> str:
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        from src.tools.builtin.file_ops import _path_hint
        hint = _path_hint(path)
        return f"[ERROR] File not found: {path}.{hint}"
    return await asyncio.to_thread(get_executor().ast_manager.get_imports, path)


@toolbox.tool(
    name="get_imported_by",
    description="Find all files in the workspace that import the target module.",
)
async def get_imported_by(
    module: Annotated[
        str,
        Field(description="The module name to search for (e.g., 'src.core.schemas')."),
    ],
) -> str:
    return await asyncio.to_thread(get_executor().ast_manager.get_imported_by, module)


@toolbox.tool(
    name="type_check_file",
    description="Run ruff and mypy on a specific file to check for syntax and type errors.",
)
async def type_check_file(
    path: Annotated[
        str,
        Field(
            description="Workspace-relative path to a Python file to run mypy and ruff on."
        ),
    ],
) -> str:
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        from src.tools.builtin.file_ops import _path_hint
        hint = _path_hint(path)
        return f"[ERROR] File not found: {path}.{hint}"
    output = []
    try:
        returncode, stdout, stderr = await run_async_subprocess(
            ["ruff", "check", str(resolved)],
            cwd=str(get_executor().workspace_root),
            timeout=10,
        )
        if returncode != 0:
            output.append(f"--- RUFF LINT ERRORS ---\n{stdout or stderr}")
        else:
            output.append("--- RUFF LINT ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] ruff is not installed or not in PATH.")

    try:
        returncode, stdout, stderr = await run_async_subprocess(
            ["mypy", str(resolved)], cwd=str(get_executor().workspace_root), timeout=20
        )
        if returncode != 0:
            output.append(f"--- MYPY TYPE ERRORS ---\n{stdout or stderr}")
        else:
            output.append("--- MYPY TYPE ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] mypy is not installed or not in PATH.")

    return "\n\n".join(output)
