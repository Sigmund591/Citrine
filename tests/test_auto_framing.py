# Citrine v0.1.5
# tests/test_auto_framing.py
# Version: 1
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))

from src.agents.middleware import PromptMiddleware

def test_auto_framing():
    middleware = PromptMiddleware(
        synthesizer_model="test-model",
        payload_token_threshold=100
    )
    
    # Create a message that generates > 100 tokens. (e.g. 100 * 4 = 400 chars)
    large_content = "This is a massive block of text. " * 50
    
    chat_history = [
        {
            "role": "user",
            "content": f"Please summarize this document:\n{large_content}",
            "turn": "1",
            "timestamp": "2026-07-04"
        }
    ]
    
    messages = middleware.format_request(chat_history, "System Prompt")
    
    processed_content = messages[1]["content"]
    
    print("Processed Content Length:", len(processed_content))
    if "<context_document>" in processed_content and "<system_notice>" in processed_content:
        print("[SUCCESS] The large payload was correctly Auto-Framed!")
        print("--- EXTRACT ---")
        print(processed_content[:300] + "\n...\n" + processed_content[-300:])
    else:
        print("[FAILED] The payload was not wrapped.")
        print(processed_content)
        
if __name__ == "__main__":
    test_auto_framing()
