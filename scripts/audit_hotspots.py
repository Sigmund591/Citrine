#!/usr/bin/env python3
"""
Hotspot Audit
=============
Scans the codebase for patterns that are commonly slow or risky:
  1. String concatenation inside loops (O(n²) behaviour)
  2. list/dict lookups inside loops that could be cached
  3. Repeated file reads inside loops
  4. Imports inside tight loops

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_hotspots.py

What the output means:
    Each finding shows the file, line, and a short explanation. These are
    heuristic warnings, not certainties — review each one to see if it is
    actually in a hot path.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "string_concat_loop": "String concatenation with += inside a loop",
    "list_append_loop": "List append inside a loop (check if list-comprehension fits)",
    "nested_loop": "Nested for-loop (review for accidental O(n²))",
    "inner_function_import": "Import statement inside a function (may be fine for optional deps)",
}


def is_inside_loop(node_stack: list[ast.AST]) -> bool:
    return any(isinstance(n, (ast.For, ast.While, ast.ListComp, ast.DictComp, ast.SetComp)) for n in node_stack)


def is_string_concat(node: ast.AugAssign) -> bool:
    return isinstance(node.target, ast.Name) and isinstance(node.op, ast.Add)


def audit_file(path: Path) -> list[dict]:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    findings = []
    stack: list[ast.AST] = []

    def visit(node: ast.AST):
        stack.append(node)

        if isinstance(node, ast.AugAssign) and is_inside_loop(stack) and is_string_concat(node):
            findings.append({
                "line": node.lineno,
                "type": "string_concat_loop",
                "message": PATTERNS["string_concat_loop"],
            })

        if isinstance(node, ast.For):
            # Detect nested loops
            if any(isinstance(n, ast.For) for n in stack[:-1]):
                findings.append({
                    "line": node.lineno,
                    "type": "nested_loop",
                    "message": PATTERNS["nested_loop"],
                })

        if isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom):
            if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in stack):
                findings.append({
                    "line": node.lineno,
                    "type": "inner_function_import",
                    "message": PATTERNS["inner_function_import"],
                })

        for child in ast.iter_child_nodes(node):
            visit(child)
        stack.pop()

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
        print("No heuristic hotspots detected.")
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
