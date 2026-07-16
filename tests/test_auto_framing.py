# Citrine v0.2.0
# tests/test_auto_framing.py
# Version: 1
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))

from src.agents.session_log import SessionLog

def test_auto_framing():
    # Create a message that generates > 4000 tokens. (e.g. 4000 * 4 = 16000 chars)
    large_content = "This is a massive block of text. " * 600
    
    chat_history = [
        {
            "role": "user",
            "content": f"Please summarize this document:\n{large_content}",
            "turn": 1,
            "timestamp": "2026-07-04"
        }
    ]
    
    log = SessionLog._from_v1(chat_history)
    messages = log.to_request("System Prompt", 100000, 1500)
    
    processed_content = messages[1]["content"]
    
    assert "<context_document>" in processed_content
    assert "<system_notice>" in processed_content
    assert "large data payload" in processed_content
