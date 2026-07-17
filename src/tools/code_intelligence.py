# Citrine v0.2.0
# src/tools/code_intelligence.py
# Version: 1
# Purpose: Provides structural awareness of the project to the LLM agent.
# Primary: ASTManager - Parses Python ASTs to provide context without reading full files.

import ast
from pathlib import Path
from src.utils.file_utils import iter_ast_trees


class ASTManager:
    """
    Provides structural awareness of the project to the LLM agent.
    Reduces context window exhaustion by avoiding full file reads via regex/grep.
    """

    def __init__(self, workspace_root: Path):
        self.root = workspace_root

    def _iter_ast_trees(self):
        """Generator to parse Python files and yield (path, AST or Exception)."""
        yield from iter_ast_trees(self.root)

    def get_project_outline(self) -> str:
        """Returns a dense map of all function/class signatures across the workspace."""
        outline = []
        for path, tree_or_err in self._iter_ast_trees():
            if isinstance(tree_or_err, Exception):
                outline.append(f"  [ERROR parsing {path.name}: {tree_or_err}]")
                continue

            outline.append(f"FILE: {path.relative_to(self.root)}")
            for node in ast.walk(tree_or_err):
                if isinstance(node, ast.ClassDef):
                    outline.append(f"  CLASS: {node.name}")
                if isinstance(node, ast.FunctionDef):
                    args = [a.arg for a in node.args.args]
                    outline.append(f"    FUNC: {node.name}({', '.join(args)})")

        return "\n".join(outline)

    def find_function_references(self, func_name: str) -> str:
        """Finds where a specific function is defined and called."""
        refs = []
        for path, tree_or_err in self._iter_ast_trees():
            if isinstance(tree_or_err, Exception):
                continue

            found_in_file = False
            for node in ast.walk(tree_or_err):
                if isinstance(node, ast.FunctionDef) and node.name == func_name:
                    if not found_in_file:
                        refs.append(f"\nFILE: {path.relative_to(self.root)}")
                        found_in_file = True
                    refs.append(f"  [DEF] Line {node.lineno}: {func_name}(...)")

                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id == func_name:
                        if not found_in_file:
                            refs.append(f"\nFILE: {path.relative_to(self.root)}")
                            found_in_file = True
                        refs.append(f"  [CALL] Line {node.lineno}: {func_name}(...)")
                    elif (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == func_name
                    ):
                        if not found_in_file:
                            refs.append(f"\nFILE: {path.relative_to(self.root)}")
                            found_in_file = True
                        refs.append(
                            f"  [CALL] Line {node.lineno}: obj.{func_name}(...)"
                        )

        if not refs:
            return f"No references found for '{func_name}'"
        return "\n".join(refs)

    def find_class_references(self, class_name: str) -> str:
        """Finds where a specific class is defined and instantiated/inherited."""
        refs = []
        for path, tree_or_err in self._iter_ast_trees():
            if isinstance(tree_or_err, Exception):
                continue

            found_in_file = False
            for node in ast.walk(tree_or_err):
                if isinstance(node, ast.ClassDef):
                    # Definition
                    if node.name == class_name:
                        if not found_in_file:
                            refs.append(f"\nFILE: {path.relative_to(self.root)}")
                            found_in_file = True
                        refs.append(f"  [DEF] Line {node.lineno}: class {class_name}")

                    # Inheritance
                    for base in node.bases:
                        if isinstance(base, ast.Name) and base.id == class_name:
                            if not found_in_file:
                                refs.append(f"\nFILE: {path.relative_to(self.root)}")
                                found_in_file = True
                            refs.append(
                                f"  [INHERIT] Line {node.lineno}: class {node.name}({class_name})"
                            )

                # Instantiation or usage
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id == class_name:
                        if not found_in_file:
                            refs.append(f"\nFILE: {path.relative_to(self.root)}")
                            found_in_file = True
                        refs.append(
                            f"  [INSTANTIATE] Line {node.lineno}: {class_name}(...)"
                        )

        return (
            "\n".join(refs) if refs else f"No references found for class: {class_name}"
        )

    def get_file_outline(self, rel_path: str) -> str:
        """Parses a single file and returns a highly detailed AST map."""
        target_path = (self.root / rel_path).resolve()
        if not target_path.exists() or not target_path.is_file():
            return f"Error: File {rel_path} not found."

        try:
            content = target_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(content)
        except SyntaxError as e:
            return f"Syntax Error in {rel_path}: {e}"
        except Exception as e:
            return f"Error reading {rel_path}: {e}"

        outline = [f"=== DETAILED OUTLINE: {rel_path} ==="]

        # File level docstring
        docstring = ast.get_docstring(tree)
        if docstring:
            outline.append(f"FILE DOCSTRING:\n{docstring.strip()}\n")

        # Global variables / imports (simplified)
        imports = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                imports.append(f"{node.module} ({len(node.names)} imports)")

        if imports:
            outline.append(f"IMPORTS: {', '.join(imports)}")

        # Walk body for classes and functions
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
                base_str = f"({', '.join(bases)})" if bases else ""
                outline.append(f"\nCLASS {node.name}{base_str} (Line {node.lineno}):")

                cls_doc = ast.get_docstring(node)
                if cls_doc:
                    outline.append(f'  """{cls_doc.split(chr(10))[0]}..."""')

                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        args = [a.arg for a in item.args.args if a.arg != "self"]
                        outline.append(
                            f"  - def {item.name}(self, {', '.join(args)}) (Line {item.lineno})"
                        )

            elif isinstance(node, ast.FunctionDef):
                args = [a.arg for a in node.args.args]
                outline.append(
                    f"\nFUNCTION {node.name}({', '.join(args)}) (Line {node.lineno}):"
                )
                func_doc = ast.get_docstring(node)
                if func_doc:
                    outline.append(f'  """{func_doc.split(chr(10))[0]}..."""')

        return "\n".join(outline)

    def read_symbol(self, rel_path: str, symbol_name: str) -> str:
        """Parses a file and returns the exact source code block for a given class or function."""
        target_path = (self.root / rel_path).resolve()
        if not target_path.exists() or not target_path.is_file():
            return f"Error: File {rel_path} not found."

        try:
            content = target_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(content)
        except Exception as e:
            return f"Error reading/parsing {rel_path}: {e}"

        lines = content.splitlines(keepends=True)

        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == symbol_name:
                    # In Python 3.8+, AST nodes have end_lineno
                    s_idx = node.lineno - 1
                    e_idx = getattr(node, "end_lineno", len(lines))

                    # For classes, we might want to include decorators that precede the class def,
                    # but node.lineno is usually the first decorator.
                    # Wait, node.lineno actually points to the `def` or `@decorator` line.

                    sliced_lines = lines[s_idx:e_idx]
                    numbered_lines = []
                    for i, line in enumerate(sliced_lines):
                        numbered_lines.append(f"{s_idx + i + 1:4d} | {line}")

                    header = f"--- {rel_path} (Symbol: {symbol_name}, Lines {s_idx + 1}-{e_idx}) ---\n"
                    return header + "".join(numbered_lines)

        return f"Error: Symbol '{symbol_name}' not found in {rel_path}."

    def get_imports(self, rel_path: str) -> str:
        """Returns all modules imported by the specified file."""
        target_path = (self.root / rel_path).resolve()
        if not target_path.exists() or not target_path.is_file():
            return f"Error: File {rel_path} not found."

        try:
            content = target_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(content)
        except Exception as e:
            return f"Error reading/parsing {rel_path}: {e}"

        imports = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(f"import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                names = [alias.name for alias in node.names]
                imports.append(f"from {node.module} import {', '.join(names)}")

        if not imports:
            return f"No imports found in {rel_path}."
        return "\n".join(imports)

    def get_imported_by(self, target_module: str) -> str:
        """Finds all files in the workspace that import the target module (e.g., 'src.core.schemas')."""
        refs = []
        for path, tree_or_err in self._iter_ast_trees():
            if isinstance(tree_or_err, Exception):
                continue

            found = False
            for node in getattr(tree_or_err, "body", []):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == target_module or alias.name.startswith(
                            f"{target_module}."
                        ):
                            found = True
                elif isinstance(node, ast.ImportFrom):
                    if node.module and (
                        node.module == target_module
                        or node.module.startswith(f"{target_module}.")
                    ):
                        found = True
            if found:
                refs.append(str(path.relative_to(self.root)))

        if not refs:
            return f"No files import '{target_module}'."
        return "\n".join(refs)
