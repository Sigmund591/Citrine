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
    
    # 2. Ablate 'run_bash' tool
    original_tools = copy.copy(registry.unlocked_tools)
    
    def remove_bash():
        if "run_bash" in registry.unlocked_tools:
            registry.unlocked_tools.remove("run_bash")
            
    def restore_tools():
        registry.unlocked_tools = copy.copy(original_tools)
        
    await run_ablation("Without 'run_bash' Tool", remove_bash, restore_tools)
    
    # 3. Ablate 'write_file' tool
    def remove_write():
        if "write_file" in registry.unlocked_tools:
            registry.unlocked_tools.remove("write_file")
            
    await run_ablation("Without 'write_file' Tool", remove_write, restore_tools)

if __name__ == "__main__":
    asyncio.run(main())
