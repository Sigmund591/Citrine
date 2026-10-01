#!/usr/bin/env python3
"""
Memory Profiler (tracemalloc)
=============================
Takes a memory snapshot before and after running some code and shows the
biggest memory growers.

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_memory_profile.py

What the output means:
    Each row shows:
      Size          - how many bytes were allocated by that code location
      Count         - how many separate allocations
      Average       - average bytes per allocation
      Location      - file and line number
    The top lines are the places that allocated the most memory while your
    code ran.

You can change the CODE variable below to profile any function you like.
"""

import sys
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Example: profile building the memory index.
CODE = """
from src.memory.memory_scribe import MemoryScribe
from pathlib import Path

scribe = MemoryScribe(Path("."), "audit")
scribe.rebuild_index()
print("Index rebuilt.")
"""


def main():
    tracemalloc.start()

    before = tracemalloc.take_snapshot()
    exec(CODE, {"__name__": "__main__"})
    after = tracemalloc.take_snapshot()

    top_stats = after.compare_to(before, "lineno")

    print("Top 20 memory growers (lineno):")
    for stat in top_stats[:20]:
        print(stat)

    current, peak = tracemalloc.get_traced_memory()
    print(f"\nCurrent memory: {current / 1024 / 1024:.2f} MB")
    print(f"Peak memory:    {peak / 1024 / 1024:.2f} MB")

    tracemalloc.stop()


if __name__ == "__main__":
    main()
