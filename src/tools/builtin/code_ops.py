# Citrine v0.0.9
# src/tools/builtin/code_ops.py
# Version: 1
# Purpose: Built-in tools for code structure analysis and file operations.

from src.tools.tool_executor import mcp, get_executor
from pydantic import BaseModel, Field
from typing import Annotated, Any
from src.tools.subprocess_utils import run_async_subprocess
from pathlib import Path

class NoArgs(BaseModel):
    """For tools that take no arguments (e.g., get_project_outline, get_env)."""
    pass

@mcp.tool(name="get_project_outline", description="Return a structural map of all classes and functions across the Python project.")
def get_project_outline() -> str:
    return get_executor().ast_manager.get_project_outline()

class FindFuncRefsArgs(BaseModel):
    func_name: str = Field(..., min_length=1, description="Function name to locate.")

@mcp.tool(name="find_function_references", description="Search the codebase for definitions and calls of a specific function.")
def find_function_references(func_name: Annotated[str, Field(description="Function name to locate.")]) -> str:
    return get_executor().ast_manager.find_function_references(func_name)

class FindClassRefsArgs(BaseModel):
    class_name: str = Field(..., min_length=1, description="Class name to locate (definitions and instantiations).")

@mcp.tool(name="find_class_references", description="Search the codebase for definitions, inheritance, and instantiations of a specific class.")
def find_class_references(class_name: Annotated[str, Field(description="Class name to locate (definitions and instantiations).")]) -> str:
    return get_executor().ast_manager.find_class_references(class_name)

class GetFileOutlineArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to parse for an AST map.")

@mcp.tool(name="get_file_outline", description="Get the structural outline (classes, functions, methods) of a Python file.")
def get_file_outline(path: Annotated[str, Field(description="Workspace-relative path to a Python file to run mypy and ruff on.")]) -> str:
    return get_executor().ast_manager.get_file_outline(path)

class ReadSymbolArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path.")
    symbol_name: str = Field(..., min_length=1, description="The exact name of the class or function to read.")

@mcp.tool(name="read_symbol", description="Read the full source code of a specific class or function.")
def read_symbol(path: Annotated[str, Field(description="Workspace-relative path to a Python file to run mypy and ruff on.")], symbol_name: Annotated[str, Field(description="The exact name of the class or function to read.")]) -> str:
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        return f"[ERROR] File not found: {path}"
    return get_executor().ast_manager.read_symbol(str(path), symbol_name)

class GetImportsArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to parse imports for.")

@mcp.tool(name="get_imports", description="Get all modules that the target file imports.")
def get_imports(path: Annotated[str, Field(description="Workspace-relative path to a Python file to run mypy and ruff on.")]) -> str:
    return get_executor().ast_manager.get_imports(path)

class GetImportedByArgs(BaseModel):
    module: str = Field(..., min_length=1, description="The module name to search for (e.g., 'src.core.schemas').")

@mcp.tool(name="get_imported_by", description="Find all files in the workspace that import the target module.")
def get_imported_by(module: Annotated[str, Field(description="The module name to search for (e.g., 'src.core.schemas")]) -> str:
    return get_executor().ast_manager.get_imported_by(module)

class TypeCheckArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative path to a Python file to run mypy and ruff on.")

@mcp.tool(name="type_check_file", description="Run ruff and mypy on a specific file to check for syntax and type errors.")
async def type_check_file(path: Annotated[str, Field(description="Workspace-relative path to a Python file to run mypy and ruff on.")]) -> str:
    resolved = get_executor()._resolve_path(path)
    output = []
    try:
        returncode, stdout, stderr = await run_async_subprocess(["ruff", "check", str(resolved)], cwd=str(get_executor().workspace_root), timeout=10)
        if returncode != 0:
            output.append(f"--- RUFF LINT ERRORS ---\n{stdout or stderr}")
        else:
            output.append("--- RUFF LINT ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] ruff is not installed or not in PATH.")
        
    try:
        returncode, stdout, stderr = await run_async_subprocess(["mypy", str(resolved)], cwd=str(get_executor().workspace_root), timeout=20)
        if returncode != 0:
            output.append(f"--- MYPY TYPE ERRORS ---\n{stdout or stderr}")
        else:
            output.append("--- MYPY TYPE ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] mypy is not installed or not in PATH.")
        
    return "\n\n".join(output)
