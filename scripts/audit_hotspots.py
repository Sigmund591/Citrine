#!/usr/bin/env python3
"""
Hotspot Audit
=============
Scans the codebase for patterns that are commonly slow or risky:
  1. String concatenation inside loops (O(n²) behavior)
  2. Repeated file reads inside loops
  3. Imports inside tight loops
  4. Linear search inside loops

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_hotspots.py

What the output means:
    Each finding shows the file, line, and a short explanation. These are
    heuristic warnings, not certainties — review each one to see if it is
    actually in a hot path.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS = {
    "string_concat_loop": "String concatenation with += inside a loop (O(n²) behavior)",
    "import_inside_loop": "Import statement executed repeatedly inside a loop",
    "nested_loop": "Nested for-loop (potential O(n²) cross-product)",
    "file_io_loop": "File read inside a loop (verify if read can be hoisted)",
    "linear_search_loop": "Linear search (in <list>) inside a loop (consider set lookup)",
}


def is_inside_loop(node_stack: list[ast.AST]) -> bool:
    """Checks if the node is executing repeatedly inside a loop/comprehension body,
    stopping when crossing a function or class boundary and excluding loop iterators.
    """
    for i in range(len(node_stack) - 1, 0, -1):
        parent = node_stack[i - 1]
        child = node_stack[i]
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return False
        if isinstance(parent, (ast.For, ast.AsyncFor)):
            # If child is the loop's iterable (iter) or target, it is not inside the loop body
            if child is parent.iter or child is parent.target:
                return False
            return True
        if isinstance(parent, ast.While):
            if child is parent.test:
                return False
            return True
        if isinstance(parent, (ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)):
            return True
    return False


def extract_referenced_names(expr: ast.AST | None) -> set[str]:
    """Recursively extracts all Name ids referenced within an AST expression."""
    if expr is None:
        return set()
    return {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}


def is_known_numeric_value(node: ast.AST) -> bool:
    """Detects values that are definitely numeric and not strings."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float, complex))
    if isinstance(node, ast.Call):
        # len(...) returns int
        if isinstance(node.func, ast.Name) and node.func.id == "len":
            return True
    if isinstance(node, ast.BinOp):
        return is_known_numeric_value(node.left) and is_known_numeric_value(node.right)
    return False


def is_known_string_value(node: ast.AST) -> bool:
    """Detects values that are definitely strings."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, (ast.JoinedStr, ast.FormattedValue)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        # Common string methods
        if node.func.attr in {"format", "strip", "lstrip", "rstrip", "lower", "upper", "replace"}:
            return True
    return False


def is_benign_nested_loop(
    outer_node: ast.For | ast.AsyncFor, inner_node: ast.For | ast.AsyncFor
) -> bool:
    """Filters out common linear traversals that are not O(n²) cross products.

    Examples:
      - `for root, _, files in os.walk(...): for f in files:` (flat traversal)
      - `for path in files: for node in ast.walk(tree):` (AST node traversal)
    """
    # Check inner loop iterable call
    if isinstance(inner_node.iter, ast.Call):
        func = inner_node.iter.func
        # ast.walk(...), iter_child_nodes(...)
        if isinstance(func, ast.Attribute) and func.attr in {"walk", "iter_child_nodes"}:
            return True
        if isinstance(func, ast.Name) and func.id in {"walk", "iter_child_nodes"}:
            return True

    # Check os.walk pattern: inner loop iterating over 'files' or 'filenames'
    if isinstance(inner_node.iter, ast.Name) and inner_node.iter.id in {
        "files", "filenames", "md_files"
    }:
        if isinstance(outer_node.iter, ast.Call):
            outer_func = outer_node.iter.func
            if (isinstance(outer_func, ast.Attribute) and outer_func.attr == "walk") or (
                isinstance(outer_func, ast.Name) and outer_func.id == "walk"
            ):
                return True

    return False


def audit_file(path: Path) -> list[dict]:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    findings = []
    stack: list[ast.AST] = []

    # Stack of scope symbol tables to prevent variable type leaks across functions/classes
    scope_var_types: list[dict[str, type]] = [{}]
    # Map each loop node to variables derived from its target
    loop_derived_vars: dict[ast.AST, set[str]] = {}

    def get_var_type(name: str) -> type | None:
        for scope in reversed(scope_var_types):
            if name in scope:
                return scope[name]
        return None

    def visit(node: ast.AST):
        is_scope_boundary = isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
            ),
        )
        if is_scope_boundary:
            scope_var_types.append({})

        is_loop = isinstance(node, (ast.For, ast.AsyncFor))
        if is_loop:
            loop_derived_vars[node] = extract_referenced_names(getattr(node, "target", None))

        stack.append(node)

        # Track variable assignments in current scope
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for target_id in extract_referenced_names(target):
                    if isinstance(node.value, ast.Constant):
                        scope_var_types[-1][target_id] = type(node.value.value)

                    # Track variables derived from active loop targets
                    # (e.g. turn_md = turn_sub / "turn.md")
                    value_names = extract_referenced_names(node.value)
                    for loop_node, d_vars in loop_derived_vars.items():
                        if loop_node in stack:
                            if value_names & d_vars:
                                d_vars.add(target_id)
                            else:
                                d_vars.discard(target_id)

        # 1. String concatenation with += inside a loop
        if (
            isinstance(node, ast.AugAssign)
            and isinstance(node.op, ast.Add)
            and is_inside_loop(stack)
        ):
            target_id = node.target.id if isinstance(node.target, ast.Name) else None
            # Exclude known numerics
            if not is_known_numeric_value(node.value):
                # Flag if value is known string OR target was initialized as str in current scope
                if is_known_string_value(node.value) or (
                    target_id and get_var_type(target_id) is str
                ):
                    findings.append({
                        "line": node.lineno,
                        "type": "string_concat_loop",
                        "message": PATTERNS["string_concat_loop"],
                    })

        # 2. Imports inside loops (repeated execution in loop)
        if isinstance(node, (ast.Import, ast.ImportFrom)) and is_inside_loop(stack):
            findings.append({
                "line": node.lineno,
                "type": "import_inside_loop",
                "message": PATTERNS["import_inside_loop"],
            })

        # 3. Nested for-loops (filtering out standard benign traversals)
        if isinstance(node, (ast.For, ast.AsyncFor)):
            enclosing_for = next(
                (n for n in reversed(stack[:-1]) if isinstance(n, (ast.For, ast.AsyncFor))),
                None,
            )
            if enclosing_for and not is_benign_nested_loop(enclosing_for, node):
                findings.append({
                    "line": node.lineno,
                    "type": "nested_loop",
                    "message": PATTERNS["nested_loop"],
                })

        # 4. File read calls inside loops
        if isinstance(node, ast.Call) and is_inside_loop(stack):
            is_file_read = False
            if isinstance(node.func, ast.Attribute) and node.func.attr in {
                "read_text", "read_bytes"
            }:
                is_file_read = True
            elif isinstance(node.func, ast.Name) and node.func.id == "open":
                # Check mode: only flag if opened for reading (default is "r")
                mode = "r"
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    mode = node.args[1].value
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        mode = kw.value.value
                if "r" in mode and not any(w in mode for w in ("w", "a", "x")):
                    is_file_read = True

            # If inside loop and does not directly reference loop target variable
            if is_file_read:
                # Find all enclosing loops on the stack
                enclosing_loops = [
                    n for n in stack[:-1]
                    if isinstance(n, (ast.For, ast.AsyncFor, ast.While))
                ]
                if enclosing_loops:
                    all_d_vars = set()
                    for loop_node in enclosing_loops:
                        all_d_vars.update(loop_derived_vars.get(loop_node, set()))

                    func_names = extract_referenced_names(getattr(node.func, "value", None))
                    arg_names = set().union(*(extract_referenced_names(a) for a in node.args))
                    called_names = func_names | arg_names

                    if all_d_vars and (called_names & all_d_vars):
                        # Benign: iterates files or derived paths and reads each once
                        pass
                    else:
                        findings.append({
                            "line": node.lineno,
                            "type": "file_io_loop",
                            "message": PATTERNS["file_io_loop"],
                        })

        # 5. Linear membership check inside loops (e.g. `x in [...]`)
        if isinstance(node, ast.Compare) and is_inside_loop(stack):
            for op, comparator in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn)):
                    # Checking against large list literal inside loop
                    if isinstance(comparator, ast.List) and len(comparator.elts) > 3:
                        findings.append({
                            "line": node.lineno,
                            "type": "linear_search_loop",
                            "message": PATTERNS["linear_search_loop"],
                        })

        for child in ast.iter_child_nodes(node):
            visit(child)
        stack.pop()

        if is_loop and node in loop_derived_vars:
            del loop_derived_vars[node]

        if is_scope_boundary:
            scope_var_types.pop()

    visit(tree)
    return findings


def main():
    all_findings = []
    for py_file in sorted((ROOT / "src").rglob("*.py")):
        all_findings.extend(
            {"file": py_file.relative_to(ROOT), **finding}
            for finding in audit_file(py_file)
        )

    if not all_findings:
        print("No heuristic hotspots detected across src/.")
        return

    grouped = {}
    for f in all_findings:
        grouped.setdefault(f["type"], []).append(f)

    for ftype, items in grouped.items():
        print(f"\n{PATTERNS[ftype]} ({len(items)} found):")
        for item in items:
            print(f"  {item['file']}:{item['line']}")

    print(f"\nTotal findings: {len(all_findings)}")


if __name__ == "__main__":
    main()
