# Citrine v0.5.0
# src/tools/code_intelligence.py
# Purpose: Provides structural awareness of the project to the LLM agent.
# Primary: ASTManager - Parses Python ASTs (and tree-sitter languages when installed)
#   to provide context without reading full files.

import ast
from pathlib import Path

from src.utils import lang_parse, llm_utils
from src.utils.file_utils import iter_ast_trees, iter_workspace_files


class ASTManager:
    """
    Provides structural awareness of the project to the LLM agent.
    Reduces context window exhaustion by avoiding full file reads via regex/grep.

    Python is parsed with the stdlib `ast` module; JavaScript, TypeScript, Rust,
    Go, and C/C++ are parsed with tree-sitter when the optional language packs
    are installed. Without them, behavior degrades gracefully to Python-only.
    """

    def __init__(self, workspace_root: Path):
        self.root = workspace_root.resolve()

    def _iter_ast_trees(self, root: Path | None = None):
        """Generator to parse Python files and yield (path, AST or Exception)."""
        yield from iter_ast_trees(root or self.root)

    def _iter_lang_files(self, root: Path | None = None):
        """Yields non-Python source files parseable by an installed tree-sitter pack."""
        if not lang_parse.available():
            return
        exts = lang_parse.supported_extensions()
        if exts:
            yield from iter_workspace_files(root or self.root, exts)

    def _parse_lang_file(self, rel_path: str):
        """Tree-sitter parse of a non-Python file. Returns (tree, content, lang_key, error)."""
        target_path = (self.root / rel_path).resolve()
        if not target_path.is_relative_to(self.root):
            return None, "", "", f"Error: Access denied. Path {rel_path} escapes workspace."
        if not target_path.exists() or not target_path.is_file():
            return None, "", "", f"Error: File {rel_path} not found."
        lang_key = lang_parse.language_key_for(target_path)
        if lang_key is None:
            return None, "", "", f"Error: No parser available for {target_path.suffix} files."
        parsed = lang_parse.parse_file(target_path)
        if parsed is None:
            return None, "", "", f"Error: Could not parse {rel_path} (tree-sitter unavailable or failed)."
        tree, source_bytes = parsed
        content = source_bytes.decode("utf-8", errors="replace")
        return tree, content, lang_key, None

    def get_project_outline(self, target_dir: str = "") -> str:
        """Returns a dense map of all function/class signatures across the workspace or a target directory.

        Treats large outlines like a document: bounds total output and applies middle-truncation
        (keeping head and tail with an actionable notice) so it fits cleanly in context without
        triggering artifact disk archiving.
        """
        search_root = self.root
        if target_dir:
            candidate = (self.root / target_dir).resolve()
            if not candidate.is_relative_to(self.root):
                return f"[ERROR] Access denied: '{target_dir}' escapes workspace."
            if not candidate.exists() or not candidate.is_dir():
                return f"[ERROR] Directory not found: '{target_dir}'"
            search_root = candidate

        lines: list[str] = []
        is_whole_project = search_root == self.root

        for path, tree_or_err in self._iter_ast_trees(search_root):
            # When surveying the whole project, omit tests and evals to preserve high-level architectural signal
            rel_parts = path.relative_to(self.root).parts
            if is_whole_project and any(p in ("tests", "evals") for p in rel_parts):
                continue

            if isinstance(tree_or_err, Exception):
                lines.append(f"FILE: {path.relative_to(self.root)}\n")
                lines.append(f"  [ERROR parsing {path.name}: {tree_or_err}]\n")
                continue

            file_lines = [f"FILE: {path.relative_to(self.root)}\n"]
            # Top-level body definitions (classes and functions)
            for node in getattr(tree_or_err, "body", []):
                if isinstance(node, ast.ClassDef):
                    file_lines.append(f"  CLASS: {node.name}\n")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in node.args.args]
                    file_lines.append(f"    FUNC: {node.name}({', '.join(args)})\n")

            if len(file_lines) > 1:
                lines.extend(file_lines)

        for path in self._iter_lang_files(search_root):
            rel_parts = path.relative_to(self.root).parts
            if is_whole_project and any(p in ("tests", "evals") for p in rel_parts):
                continue
            lang_key = lang_parse.language_key_for(path)
            parsed = lang_parse.parse_file(path)
            if lang_key is None or parsed is None:
                continue
            tree, _source = parsed
            file_lines = [f"FILE: {path.relative_to(self.root)}\n"]
            for sym in lang_parse.extract_definitions(tree, lang_key):
                if sym.kind in lang_parse.CLASS_KINDS:
                    file_lines.append(f"  CLASS: {sym.name}\n")
                else:
                    file_lines.append(f"    FUNC: {sym.name}{sym.params or '(...)'}\n")
            if len(file_lines) > 1:
                lines.extend(file_lines)

        if not lines:
            return f"[INFO] No source files found under '{target_dir or '.'}'."

        return llm_utils.truncate_lines_middle(
            lines,
            max_chars=8000,
            custom_notice="Use get_project_outline(target_dir='...') or get_file_outline(path='...') to inspect specific directories and files",
        )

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

        for path in self._iter_lang_files():
            lang_key = lang_parse.language_key_for(path)
            parsed = lang_parse.parse_file(path)
            if lang_key is None or parsed is None:
                continue
            tree, _source = parsed
            found_in_file = False
            for sym in lang_parse.extract_definitions(tree, lang_key):
                if sym.name == func_name and sym.kind in lang_parse.FUNC_KINDS:
                    if not found_in_file:
                        refs.append(f"\nFILE: {path.relative_to(self.root)}")
                        found_in_file = True
                    refs.append(f"  [DEF] Line {sym.line}: {func_name}(...)")
            for callee, line, is_method in lang_parse.extract_calls(tree, lang_key):
                if callee == func_name:
                    if not found_in_file:
                        refs.append(f"\nFILE: {path.relative_to(self.root)}")
                        found_in_file = True
                    prefix = "obj." if is_method else ""
                    refs.append(f"  [CALL] Line {line}: {prefix}{func_name}(...)")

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

        for path in self._iter_lang_files():
            lang_key = lang_parse.language_key_for(path)
            parsed = lang_parse.parse_file(path)
            if lang_key is None or parsed is None:
                continue
            tree, _source = parsed
            found_in_file = False

            def _header():
                nonlocal found_in_file
                if not found_in_file:
                    refs.append(f"\nFILE: {path.relative_to(self.root)}")
                    found_in_file = True

            for sym in lang_parse.extract_definitions(tree, lang_key):
                if sym.name == class_name and sym.kind in lang_parse.CLASS_KINDS:
                    _header()
                    refs.append(f"  [DEF] Line {sym.line}: class {class_name}")
            for child, parent, line in lang_parse.extract_heritage(tree, lang_key):
                if parent == class_name:
                    _header()
                    refs.append(f"  [INHERIT] Line {line}: class {child}({class_name})")
            for callee, line in lang_parse.extract_instantiations(tree, lang_key):
                if callee == class_name:
                    _header()
                    refs.append(f"  [INSTANTIATE] Line {line}: {class_name}(...)")
            for callee, line, is_method in lang_parse.extract_calls(tree, lang_key):
                if callee == class_name and not is_method:
                    _header()
                    refs.append(f"  [INSTANTIATE] Line {line}: {class_name}(...)")

        return (
            "\n".join(refs) if refs else f"No references found for class: {class_name}"
        )

    def _parse_file(self, rel_path: str) -> tuple[ast.Module | None, str, str | None]:
        """Helper to read and parse a file safely."""
        target_path = (self.root / rel_path).resolve()
        if not target_path.is_relative_to(self.root):
            return None, "", f"Error: Access denied. Path {rel_path} escapes workspace."
        if not target_path.exists() or not target_path.is_file():
            return None, "", f"Error: File {rel_path} not found."

        try:
            content = target_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(content)
            return tree, content, None
        except SyntaxError as e:
            return None, "", f"Syntax Error in {rel_path}: {e}"
        except Exception as e:
            return None, "", f"Error reading/parsing {rel_path}: {e}"

    def get_file_outline(self, rel_path: str) -> str:
        """Parses a single file and returns a highly detailed structural map."""
        if lang_parse.available() and lang_parse.language_key_for(Path(rel_path)) is not None:
            return self._lang_file_outline(rel_path)
        tree, content, error = self._parse_file(rel_path)
        if error or tree is None:
            return error or "Error parsing file."

        outline = [f"=== DETAILED OUTLINE: {rel_path} ==="]

        # File level docstring
        docstring = ast.get_docstring(tree)
        if docstring:
            outline.append(f"FILE DOCSTRING:\n{docstring.strip()}\n")

        # Global variables / imports (simplified)
        imports = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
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

    def _lang_file_outline(self, rel_path: str) -> str:
        """Tree-sitter outline for a non-Python file (JS/TS/Rust/Go/C/C++)."""
        tree, _content, lang_key, error = self._parse_lang_file(rel_path)
        if error or tree is None:
            return error or "Error parsing file."

        outline = [f"=== DETAILED OUTLINE: {rel_path} ==="]
        imports = lang_parse.extract_imports(tree, lang_key)
        if imports:
            outline.append(f"IMPORTS: {', '.join(imports)}")

        for sym in lang_parse.extract_definitions(tree, lang_key):
            if sym.kind in lang_parse.FUNC_KINDS and sym.container:
                outline.append(f"  - method {sym.name}{sym.params} (Line {sym.line})")
            elif sym.kind in lang_parse.FUNC_KINDS:
                outline.append(f"\nFUNCTION {sym.name}{sym.params} (Line {sym.line}):")
            elif not sym.container:
                outline.append(f"\n{sym.kind.upper()} {sym.name} (Line {sym.line}):")

        return "\n".join(outline)

    def read_symbol(self, rel_path: str, symbol_name: str) -> str:
        """Parses a file and returns the exact source code block for a given class or function."""
        if lang_parse.available() and lang_parse.language_key_for(Path(rel_path)) is not None:
            return self._read_lang_symbol(rel_path, symbol_name)
        tree, content, error = self._parse_file(rel_path)
        if error or tree is None:
            return error or "Error parsing file."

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

    def _read_lang_symbol(self, rel_path: str, symbol_name: str) -> str:
        """Locate a symbol via tree-sitter and return its numbered source block."""
        tree, content, lang_key, error = self._parse_lang_file(rel_path)
        if error or tree is None:
            return error or "Error parsing file."

        for sym in lang_parse.extract_definitions(tree, lang_key):
            if sym.name == symbol_name:
                lines = content.splitlines(keepends=True)
                s_idx = sym.line - 1
                e_idx = min(sym.end_line, len(lines))
                numbered = [
                    f"{s_idx + i + 1:4d} | {line}"
                    for i, line in enumerate(lines[s_idx:e_idx])
                ]
                header = f"--- {rel_path} (Symbol: {symbol_name}, Lines {s_idx + 1}-{e_idx}) ---\n"
                return header + "".join(numbered)

        return f"Error: Symbol '{symbol_name}' not found in {rel_path}."

    def get_imports(self, rel_path: str) -> str:
        """Returns all modules imported by the specified file."""
        if lang_parse.available() and lang_parse.language_key_for(Path(rel_path)) is not None:
            tree, _content, lang_key, error = self._parse_lang_file(rel_path)
            if error or tree is None:
                return error or "Error parsing file."
            imports = lang_parse.extract_imports(tree, lang_key)
            if not imports:
                return f"No imports found in {rel_path}."
            return "\n".join(imports)
        tree, content, error = self._parse_file(rel_path)
        if error or tree is None:
            return error or "Error parsing file."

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

        # Non-Python: match the module string against tree-sitter import paths.
        target_raw = target_module.strip("'\"`")
        target_pure = target_raw.lstrip("./").strip("/")
        target_dotted_slash = target_raw.replace(".", "/").lstrip("./").strip("/")
        target_stem = target_pure.rsplit(".", 1)[0] if "." in target_pure.split("/")[-1] else target_pure

        for path in self._iter_lang_files():
            lang_key = lang_parse.language_key_for(path)
            parsed = lang_parse.parse_file(path)
            if lang_key is None or parsed is None:
                continue
            tree, _source = parsed
            for imp in lang_parse.extract_imports(tree, lang_key):
                imp_clean = imp.strip("'\"`")
                imp_pure = imp_clean.lstrip("./").strip("/")
                imp_stem = imp_pure.rsplit(".", 1)[0] if "." in imp_pure.split("/")[-1] else imp_pure

                # 1. Exact or normalized path match
                if imp_clean == target_raw or imp_pure == target_pure or imp_pure == target_dotted_slash:
                    refs.append(str(path.relative_to(self.root)))
                    break

                # 2. Scoped / subpath module match (e.g. "react/jsx-runtime", "std::fmt")
                if imp_clean.startswith(f"{target_raw}/") or imp_clean.startswith(f"{target_raw}::"):
                    refs.append(str(path.relative_to(self.root)))
                    break

                # 3. Stem match (e.g. "helper" matches "./helper.js")
                if imp_stem == target_stem or imp_stem == target_dotted_slash:
                    refs.append(str(path.relative_to(self.root)))
                    break

                # 4. Trailing path match (e.g. "helper.js" matches "./components/helper.js")
                if imp_pure.endswith(f"/{target_pure}") or imp_stem.endswith(f"/{target_stem}"):
                    refs.append(str(path.relative_to(self.root)))
                    break

        if not refs:
            return f"No files import '{target_module}'."
        return "\n".join(refs)

