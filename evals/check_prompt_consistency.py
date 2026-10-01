#!/usr/bin/env python3
# Citrine v0.5.0
# evals/check_prompt_consistency.py
# Purpose: Assembles the L0 system prompt and uses a strong model to detect contradictions.

import asyncio
import os
import sys
from pathlib import Path

# Add project root to python path
sys.path.insert(0, str(Path(__file__).parent.parent))

import litellm

from src.kernel.prompt_builder import PromptBuilder


async def check_consistency(model_name: str):
    print("[*] Assembling L0 prompt...")
    workspace_root = Path(os.getcwd())
    install_dir = workspace_root
    
    builder = PromptBuilder()
    prompt = builder.build_master_index_prompt(
        workspace_root=workspace_root,
        install_dir=install_dir,
        session_id="eval_session_123"
    )
    
    print(f"[*] Prompt assembled ({len(prompt)} chars). Analyzing with {model_name}...")
    
    instruction = (
        "You are an expert prompt engineer and linter. Below is the assembled system prompt for an AI agent.\n"
        "Your task: list every pair of instructions in this prompt that conflict or contradict each other, with exact quotes.\n"
        "If you find no contradictions, state 'No contradictions found.'\n\n"
        "=== SYSTEM PROMPT START ===\n"
        f"{prompt}\n"
        "=== SYSTEM PROMPT END ===\n"
    )
    
    try:
        response = await litellm.acompletion(
            model=model_name,
            messages=[{"role": "user", "content": instruction}],
            temperature=0.0
        )
        assert not isinstance(response, litellm.CustomStreamWrapper)
        print("\n--- CONSISTENCY ANALYSIS ---\n")
        print(response.choices[0].message.content)
        print("\n--------------------------\n")
    except Exception as e:
        print(f"[!] Error calling LLM: {e}")

if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else "openai/gpt-4o"
    asyncio.run(check_consistency(model))
