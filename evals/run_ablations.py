# Citrine v0.2.0
# evals/run_ablations.py
# Version: 1
import asyncio
import copy
from unittest.mock import patch
import sys
from pathlib import Path

# Add the project root to the python path so we can import src
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.run_evals import main as run_evals_main
from src.tools.tool_executor import registry

async def run_ablation(ablation_name, setup_func, teardown_func):
    print(f"\n\n{'='*50}")
    print(f"STARTING ABLATION: {ablation_name}")
    print(f"{'='*50}")
    
    setup_func()
    try:
        await run_evals_main()
    finally:
        teardown_func()

async def main():
    # 1. Baseline
    await run_ablation("Baseline (No Ablation)", lambda: None, lambda: None)
    
    # 2. Ablate 'run_python_snippet' tool
    original_tools = copy.copy(registry.unlocked_tools)
    
    def remove_python():
        if "run_python_snippet" in registry.unlocked_tools:
            registry.unlocked_tools.remove("run_python_snippet")
            
    def restore_tools():
        registry.unlocked_tools = copy.copy(original_tools)
        
    await run_ablation("Without 'run_python_snippet' Tool", remove_python, restore_tools)
    
    # 3. Ablate 'file_system_op' tool
    def remove_fs():
        if "file_system_op" in registry.unlocked_tools:
            registry.unlocked_tools.remove("file_system_op")
            
    await run_ablation("Without 'file_system_op' Tool", remove_fs, restore_tools)

if __name__ == "__main__":
    asyncio.run(main())
