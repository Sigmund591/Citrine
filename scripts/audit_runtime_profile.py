#!/usr/bin/env python3
"""
Runtime Profiler (cProfile)
===========================
Runs a piece of Python code under cProfile and prints a sorted report.

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_runtime_profile.py

What the output means:
    Each row is one function call summary:
      ncalls        - how many times the function was called
      tottime       - total seconds spent INSIDE that function (not children)
      percall       - tottime / ncalls
      cumtime       - total seconds spent in that function AND its children
      filename:line - where the function is defined
    The list is sorted by cumulative time, so the functions at the top are
    where your program spent most of its time.

You can change the CODE variable below to profile any function you like.
"""

import cProfile
import pstats
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Example: profile end-to-end Citrine workload.
CODE = """
import asyncio
from scripts.profile_runner import run_workload

asyncio.run(run_workload())
"""


def main():
    profiler = cProfile.Profile()
    profiler.enable()
    exec(CODE, {"__name__": "__main__"})
    profiler.disable()

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats(pstats.SortKey.CUMULATIVE)
    stats.print_stats(30)  # top 30 functions

    print(stream.getvalue())


if __name__ == "__main__":
    main()
