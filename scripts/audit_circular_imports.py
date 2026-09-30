#!/usr/bin/env python3
"""
Circular Import Detector
========================
Scans every Python file under src/ and tries to import each one
in a fresh interpreter process. If an import fails with an ImportError,
the traceback is saved so you can see exactly which module caused the cycle.

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_circular_imports.py

What the output means:
    OK   -> module imported cleanly (no circular dependency on its own)
    FAIL -> module could not be imported; the saved traceback shows why
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


def discover_modules(root: Path, prefix: str):
    """Yield dotted module names for every .py file under root."""
    modules = []
    for py_file in sorted(root.rglob("*.py")):
        if py_file.name == "__init__.py":
            rel = py_file.parent.relative_to(ROOT)
            module = ".".join(rel.parts)
        else:
            rel = py_file.relative_to(ROOT)
            module = ".".join(rel.with_suffix("").parts)
        if module:
            modules.append(module)
    return modules


SKIP_MODULES = {
    # These modules start servers or block on hardware init; importing them
    # in isolation would hang rather than reveal a real circular import.
    "src.audio.stt_server",
}


def check_module(module: str) -> tuple[str, str]:
    """Try importing a module in a subprocess; return status + details."""
    if module in SKIP_MODULES:
        return "SKIP", "Known blocking/server module"

    code = (
        "import sys\n"
        f"try:\n"
        f"    import {module}\n"
        f"    print('OK')\n"
        f"except Exception as e:\n"
        f"    print('FAIL')\n"
        f"    print(type(e).__name__ + ': ' + str(e))\n"
    )
    try:
        result = subprocess.run(
            [PYTHON, "-c", code],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "Import took longer than 15s (may start a server or wait for hardware)"

    out = result.stdout.strip().splitlines()
    status = out[0] if out else "ERROR"
    detail = "\n".join(out[1:]) if len(out) > 1 else ""
    if status == "ERROR" and result.stderr.strip():
        detail = result.stderr.strip()
    return status, detail


def main():
    modules = discover_modules(ROOT / "src", "src")

    failed = []
    print(f"Checking {len(modules)} modules for circular import issues...\n")

    for module in modules:
        status, detail = check_module(module)
        if status == "SKIP":
            print(f"⊘ {module} (skipped: {detail})")
            continue
        marker = "✓" if status == "OK" else "✗"
        print(f"{marker} {module}")
        if status != "OK":
            failed.append((module, detail))

    print(f"\n{'=' * 60}")
    print(f"Checked: {len(modules)}  Failed: {len(failed)}")

    if failed:
        print("\nFailed imports (circular or broken):")
        for module, detail in failed:
            print(f"\n--- {module} ---")
            print(detail)
        sys.exit(1)
    else:
        print("No circular import failures detected.")


if __name__ == "__main__":
    main()
