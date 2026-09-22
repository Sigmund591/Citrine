#!/usr/bin/env python3
"""
String Concatenation Benchmark
==============================
Demonstrates why `+=` inside a loop gets slow for large strings and shows
how much faster `"".join()` is.

How to run:
    /mnt/970_Evo/Projects/Citrine/.venv/bin/python scripts/audit_string_concat_bench.py

What the output means:
    It runs two versions of the same work:
      "+= loop"  - the slow way (creates a new string every iteration)
      "join"     - the fast way (builds one final string)
    The "x faster" column tells you the speed-up.
"""

import timeit


def concat_loop(n: int) -> str:
    out = ""
    for i in range(n):
        out += f"line {i}\n"
    return out


def concat_join(n: int) -> str:
    parts = []
    for i in range(n):
        parts.append(f"line {i}\n")
    return "".join(parts)


def main():
    sizes = [100, 1_000, 10_000]
    for n in sizes:
        t_loop = timeit.timeit(lambda: concat_loop(n), number=10)
        t_join = timeit.timeit(lambda: concat_join(n), number=10)
        print(
            f"n={n:>6,}:  += loop {t_loop:.4f}s  |  join {t_join:.4f}s  |  "
            f"join is {(t_loop / t_join if t_join else 1):.1f}x faster"
        )


if __name__ == "__main__":
    main()
