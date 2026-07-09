# tests/kernel/test_tool_parser.py
# Purpose: Test tool call parser in src/kernel/tool_parser.py

from src.kernel.tool_parser import extract_xml_tools

def test_extract_xml_tools_json_wrapper():
    agent_text = """
    Here is a tool call:
    <tool_call>
    {"name": "list_dir", "arguments": {"DirectoryPath": "/workspace"}}
    </tool_call>
    Some trailing text.
    """
    thinking_text = "Thinking details"
    
    tool_calls, clean_agent, clean_thinking = extract_xml_tools(agent_text, thinking_text)
    
    assert tool_calls is not None
    assert len(tool_calls) == 1
    assert tool_calls[0]["function"]["name"] == "list_dir"
    assert "DirectoryPath" in tool_calls[0]["function"]["arguments"]
    assert "<tool_call>" not in clean_agent
    assert "</tool_call>" not in clean_agent
    assert "list_dir" not in clean_agent  # Removed the call text

def test_extract_xml_tools_hermes_format():
    agent_text = "Hello!"
    thinking_text = """
    <tool_call>
    <function=read_file>
    <parameter=AbsolutePath>/workspace/main.py</parameter>
    </function>
    </tool_call>
    """
    
    tool_calls, clean_agent, clean_thinking = extract_xml_tools(agent_text, thinking_text)
    
    assert tool_calls is not None
    assert len(tool_calls) == 1
    assert tool_calls[0]["function"]["name"] == "read_file"
    # Arguments might be json string
    import json
    args = json.loads(tool_calls[0]["function"]["arguments"])
    assert args["AbsolutePath"] == "/workspace/main.py"
    assert "<function=read_file>" not in clean_thinking

def test_extract_xml_tools_ignore_code_blocks():
    agent_text = """
    Please see this example tool call structure:
    ```xml
    <tool_call>
    {"name": "read_file", "arguments": {"AbsolutePath": "foo.py"}}
    </tool_call>
    ```
    I will not actually call it.
    """
    thinking_text = ""
    
    tool_calls, clean_agent, clean_thinking = extract_xml_tools(agent_text, thinking_text)
    
    # Should ignore XML tools in markdown code blocks
    assert tool_calls is None or len(tool_calls) == 0
