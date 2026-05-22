# profile_runner.py
# Purpose: Programmatically run Citrine TUI under cProfile to capture startup and shutdown profiles.

import cProfile
import pstats
import asyncio
import os
import sys

# Ensure workspace root is in path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from main import CitrineOS

async def run_profile():
    app = CitrineOS()
    # run_test runs the TUI event loop in a headless/test environment
    async with app.run_test() as pilot:
        print("App mounted. Waiting for initialization...")
        # Give enough time for eager session initialization and MCP Client start (e.g. 5 seconds)
        await pilot.pause(5.0)
        print("Shutting down cleanly...")

def main():
    print("Starting Citrine profiling session...")
    profiler = cProfile.Profile()
    profiler.enable()
    
    try:
        asyncio.run(run_profile())
    except Exception as e:
        print(f"Error during profiling: {e}", file=sys.stderr)
    finally:
        profiler.disable()
        stats = pstats.Stats(profiler)
        stats.sort_stats(pstats.SortKey.TIME)
        stats.dump_stats("citrine.prof")
        print("\n" + "="*50)
        print("Profiling complete. Stats dumped to: citrine.prof")
        print("To visualize, run:")
        print("  snakeviz citrine.prof")
        print("="*50)

if __name__ == "__main__":
    main()
