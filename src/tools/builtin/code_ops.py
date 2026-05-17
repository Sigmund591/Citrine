# Citrine v0.0.1
# src/tools/builtin/code_ops.py
# Version: 1
# Purpose: Built-in tools for code structure analysis and file operations.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
from pathlib import Path

class NoArgs(BaseModel):
    """For tools that take no arguments (e.g., get_project_outline, get_env)."""
    pass

@registry.register(
    name="get_project_outline",
    description="Return a structural map of all classes and functions across the Python project.",
    schema=NoArgs
)
def get_project_outline(context: Any = None) -> str:
    return context.ast_manager.get_project_outline()

class FindFuncRefsArgs(BaseModel):
    func_name: str = Field(..., min_length=1, description="Function name to locate.")

@registry.register(
    name="find_function_references",
    description="Search the codebase for definitions and calls of a specific function.",
    schema=FindFuncRefsArgs
)
def find_function_references(func_name: str, context: Any = None) -> str:
    return context.ast_manager.find_function_references(func_name)

class FindClassRefsArgs(BaseModel):
    class_name: str = Field(..., min_length=1, description="Class name to locate (definitions and instantiations).")

@registry.register(
    name="find_class_references",
    description="Search the codebase for definitions, inheritance, and instantiations of a specific class.",
    schema=FindClassRefsArgs
)
def find_class_references(class_name: str, context: Any = None) -> str:
    return context.ast_manager.find_class_references(class_name)

class GetFileOutlineArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to parse for an AST map.")

@registry.register(
    name="get_file_outline",
    description="Parse a Python file and return a highly detailed AST map including classes, functions, and docstrings.",
    schema=GetFileOutlineArgs
)
def get_file_outline(path: str, context: Any = None) -> str:
    return context.ast_manager.get_file_outline(path)

class ReadSymbolArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path.")
    symbol_name: str = Field(..., min_length=1, description="The exact name of the class or function to read.")

@registry.register(
    name="read_symbol",
    description="Read the exact source code block of a specific class or function.",
    schema=ReadSymbolArgs
)
def read_symbol(path: str, symbol_name: str, context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
    if not resolved.is_file():
        return f"[ERROR] File not found: {path}"
    return context._cap(context.ast_manager.read_symbol(str(path), symbol_name))

class GetImportsArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to parse imports for.")

@registry.register(
    name="get_imports",
    description="Get all external and internal modules imported by a file.",
    schema=GetImportsArgs
)
def get_imports(path: str, context: Any = None) -> str:
    return context.ast_manager.get_imports(path)

class GetImportedByArgs(BaseModel):
    module: str = Field(..., min_length=1, description="The module name to search for (e.g., 'src.core.schemas').")

@registry.register(
    name="get_imported_by",
    description="Find all files in the workspace that import a specific module.",
    schema=GetImportedByArgs
)
def get_imported_by(module: str, context: Any = None) -> str:
    return context.ast_manager.get_imported_by(module)

class TypeCheckArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative path to a Python file to run mypy and ruff on.")

@registry.register(
    name="type_check_file",
    description="Run ruff and mypy on a specific file to check for syntax and type errors.",
    schema=TypeCheckArgs
)
def type_check_file(path: str, context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
        
    output = []
    try:
        ruff = subprocess.run(["ruff", "check", str(resolved)], cwd=str(context.workspace_root), capture_output=True, text=True, timeout=10)
        if ruff.returncode != 0:
            output.append(f"--- RUFF LINT ERRORS ---\n{ruff.stdout or ruff.stderr}")
        else:
            output.append("--- RUFF LINT ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] ruff is not installed or not in PATH.")
        
    try:
        mypy = subprocess.run(["mypy", str(resolved)], cwd=context.workspace_root, capture_output=True, text=True, timeout=20)
        if mypy.returncode != 0:
            output.append(f"--- MYPY TYPE ERRORS ---\n{mypy.stdout or mypy.stderr}")
        else:
            output.append("--- MYPY TYPE ERRORS ---\nNo issues found.")
    except FileNotFoundError:
        output.append("[ERROR] mypy is not installed or not in PATH.")
        
    return context._cap("\n\n".join(output))
