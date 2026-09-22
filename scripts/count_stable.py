import asyncio
import json
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(project_root))

from src.kernel.prompt_builder import PromptBuilder
from src.tools.tool_executor import registry, discover_builtin_tools
from src.utils.llm_utils import estimate_tokens

async def main():
    workspace_root = Path.cwd()
    install_dir = project_root
    
    # Get prompt from PromptBuilder
    builder = PromptBuilder()
    full_prompt = builder.build_master_index_prompt(
        workspace_root=workspace_root,
        install_dir=install_dir,
        session_id="test-session-0000",
        active_mode="agent"
    )
    
    # The stable portion is everything before <system_file name="FILE_TREE.md">
    # If FILE_TREE isn't there, split by <system_file name="MEMORY.md">
    if '<system_file name="FILE_TREE.md">' in full_prompt:
        stable_prompt = full_prompt.split('<system_file name="FILE_TREE.md">')[0]
    elif '<system_file name="MEMORY.md">' in full_prompt:
        stable_prompt = full_prompt.split('<system_file name="MEMORY.md">')[0]
    else:
        stable_prompt = full_prompt
    
    # Get Tool Schemas
    discover_builtin_tools()
    await registry.initialize(workspace_root)
    tools = registry.get_litellm_tools()
    tools_str = json.dumps(tools)
    
    # Total stable text
    stable_text = stable_prompt + tools_str
    
    # Let's count characters and tokens
    print(f"Characters in new stable prefix (prompt + tools): {len(stable_text)}")
    print(f"Tokens using len//4 heuristic: {len(stable_text) // 4}")
    
if __name__ == "__main__":
    asyncio.run(main())
