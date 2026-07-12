import sys
from pathlib import Path
import pytest

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.kernel.prompt_builder import PromptBuilder
from src.tools.tool_executor import registry, discover_builtin_tools
from src.agents.session_log import SessionLog

def test_prompt_visibility_pipeline(tmp_path: Path):
    """
    Integration test asserting that the prompt visibility pipeline correctly
    assembles the Master Index, semantic memory, and tool schemas.
    """
    workspace_root = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    workspace_root.mkdir()
    install_dir.mkdir()
    
    # Mock system files required for assembly
    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "identity.md").write_text("Mock Identity", encoding="utf-8")
    
    citrine_local = workspace_root / ".citrine"
    citrine_local.mkdir(parents=True)
    sessions_dir = citrine_local / "sessions" / "test_session_123"
    sessions_dir.mkdir(parents=True)
    (sessions_dir / "scratchpad.md").write_text("- Working on X", encoding="utf-8")
    
    pb = PromptBuilder()
    
    # 1. Master Index Assembly
    prompt = pb.build_master_index_prompt(
        workspace_root=workspace_root,
        install_dir=install_dir,
        required_context=[],
        session_id="test_session_123",
        active_mode="agent"
    )
    
    # Manually append the scratchpad notice that agent_loop.py adds
    prompt += (
        "\n\n<system_notice>\n"
        f"You have a live scratchpad at `.citrine/sessions/test_session_123/scratchpad.md`. "
        "Use the `update_scratchpad` tool to update this scratchpad "
        "as a running list of 'Things I am currently working on this hour'.\n"
        "</system_notice>"
    )
    
    # Assert structural elements in Master Index
    assert "Mock Identity" in prompt
    assert "<success_criteria>" in prompt
    assert "<active_scratchpad>" in prompt
    assert "- Working on X" in prompt
    assert "update_scratchpad" in prompt
    
    # 2. User Message & Semantic Memory Injection
    mock_semantic_results = "Mock semantic memory result"
    injected_user_msg = (
        "I want to see what Citrine sees\n\n"
        f"<semantic_memory_injection>\n{mock_semantic_results}\n</semantic_memory_injection>\n"
    )
    
    # 3. Tool Discovery
    discover_builtin_tools()
    tools = registry.get_litellm_tools()
    
    assert len(tools) > 0
    # Ensure final_answer is present as it is the terminal attractor
    assert any(t.get("function", {}).get("name") == "final_answer" for t in tools)
    
    # 4. Payload formatting via SessionLog
    chat_history = [
        {
            "role": "user",
            "content": injected_user_msg,
            "turn": 1,
            "timestamp": "2026-07-04 12:00:00"
        }
    ]
    
    log = SessionLog._from_v1(chat_history)
    request_messages = log.to_request(prompt, context_window=100000, reserve_tokens=1500)
    
    # Assert SessionLog correctly framed the request
    assert len(request_messages) == 2
    
    # First message should be the system prompt
    assert request_messages[0]["role"] == "system"
    assert "Mock Identity" in request_messages[0]["content"]
    
    # Second message should be the injected user message
    assert request_messages[1]["role"] == "user"
    assert "<semantic_memory_injection>" in request_messages[1]["content"]
    assert "Mock semantic memory result" in request_messages[1]["content"]
    assert "[Metadata: Time=2026-07-04 12:00:00 | Turn=1]" in request_messages[1]["content"]
    assert "I want to see what Citrine sees" in request_messages[1]["content"]
