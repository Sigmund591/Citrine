# Citrine v0.0.6
# tests/test_model_integration.py
# Version: 1
# Purpose: Live LLM integration tests verifying model compliance with schemas, dialectic reasoning, and tool calls.

import pytest
import requests
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest
from src.tools.tool_executor import ToolExecutor

# --- Fixtures ---

@pytest.fixture(scope="module")
def live_kernel():
    """
    Checks if the configured LLM backend is online.
    If offline, automatically skips all tests in this module.
    """
    kernel = KernelAdapter()
    try:
        # Ping the backend to see if the server is up
        response = requests.get(kernel.base_url, timeout=2)
        response.raise_for_status()
    except requests.exceptions.RequestException:
        pytest.skip(f"LLM backend at {kernel.base_url} is unreachable. Skipping live integration tests.")
    
    return kernel

# --- Tests ---

@pytest.mark.llm
@pytest.mark.asyncio
async def test_chat_tool_emission(live_kernel):
    """Verifies the chat model successfully emits the @@TOOL_CALL: ...@@ marker or native tool calls."""
    model_name = live_kernel.config.get("model_synthesizer", "gpt-oss:20b")
    
    # We provide the system prompt detailing the tool protocol
    system_prompt = """
    You have access to the following read-only workspace tools:
    1. **read_file** — Read the full contents of a file. Parameters: `path`.

        [SYSTEM: TOOL_CALLING_PROTOCOL]
        When you need information from the workspace, you MUST call a tool using this EXACT XML format:
        <call_tool name="read_file"><path>path/to/file</path></call_tool>
        """
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "What is the content of the file 'README.md'?"}
    ]

    
    request = KernelRequest(
        messages=messages,
        model=model_name,
        max_output_tokens=4096,
        context_window=4096,
        temperature=0.0
    )
    
    response = await live_kernel.generate(request)
    
    # Regex to detect <call_tool name="...">...</call_tool>
    tool_call_re = re.compile(r'<call_tool\s+name=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</call_tool>', re.DOTALL | re.IGNORECASE)
    match = tool_call_re.search(response.text)
    
    # The test passes if the model used the XML-based marker
    has_text_marker = bool(match)
    assert has_text_marker, f"Model did not emit string-based tool calls. Response text: {response.text}"
    
    if has_text_marker:
        tool_name = match.group(1).strip()
        assert tool_name == "read_file"
