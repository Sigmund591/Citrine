#!/usr/bin/env python3
"""
Import Time Profiler
====================
Uses Python's built-in -X importtime output to rank the slowest imports.

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_import_times.py

What the output means:
    Each line shows: <microseconds> | <module name>
    The microseconds value is the cumulative time spent importing that module
    AND its dependencies. The modules at the top are the biggest contributors
    to slow startup.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable
TARGET = "main"


def main():
    result = subprocess.run(
        [PYTHON, "-X", "importtime", "-c", f"import {TARGET}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    # importtime writes to stderr in Python 3.x
    raw = result.stderr if result.stderr else result.stdout
    lines = raw.splitlines()

    entries = []
    for line in lines:
        # Typical line:
        # import time:       115 |        115 |   _io
        # We want the middle (cumulative) and rightmost (name) columns.
        if not line.startswith("import time:"):
            continue
        if "cumulative" in line and "imported package" in line:
            continue  # skip header

        # Split on "|" into columns
        cols = [c.strip() for c in line.split("|")]
        if len(cols) < 3:
            continue
        try:
            total_us = int(cols[1].replace(",", ""))
            name = cols[2].split()[0] if cols[2].split() else ""
            entries.append((total_us, name))
        except ValueError:
            continue

    entries.sort(reverse=True)

    print(f"Top 30 slowest imports for '{TARGET}' (cumulative microseconds):\n")
    for total_us, name in entries[:30]:
        ms = total_us / 1000
        print(f"{total_us:>10,} µs ({ms:>8.2f} ms) | {name}")

    if entries:
        total_ms = entries[0][0] / 1000  # top entry is the final target
        print(f"\nTotal import time for {TARGET}: ~{total_ms:.2f} ms")


if __name__ == "__main__":
    main()
