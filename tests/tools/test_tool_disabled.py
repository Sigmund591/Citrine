# Citrine v0.5.0
# tests/tools/test_tool_disabled.py
# Purpose: Verify tool enabling/disabling, bulk toggles, and invariant preservation.

from src.tools.tool_executor import ToolRegistry


def test_disable_tool_adds_to_disabled_set():
    reg = ToolRegistry()
    reg.disable_tool("read_file")
    assert "read_file" in reg.disabled_tools
    assert "read_file" in reg.unlocked_tools  # still unlocked, but disabled


def test_enable_tool_removes_from_disabled_set():
    reg = ToolRegistry()
    reg.disable_tool("read_file")
    reg.enable_tool("read_file")
    assert "read_file" not in reg.disabled_tools


def test_final_answer_can_never_be_disabled():
    reg = ToolRegistry()
    reg.disable_tool("final_answer")
    assert "final_answer" not in reg.disabled_tools

    reg.set_tool_state("final_answer", enabled=False)
    assert "final_answer" not in reg.disabled_tools

    reg.disable_all_tools()
    assert "final_answer" not in reg.disabled_tools


def test_disable_and_enable_all_tools():
    reg = ToolRegistry()
    reg.disable_all_tools()
    # All unlocked tools except final_answer are disabled
    assert "final_answer" not in reg.disabled_tools
    assert "read_file" in reg.disabled_tools

    reg.enable_all_tools()
    assert len(reg.disabled_tools) == 0


def test_get_litellm_tools_excludes_disabled_tools():
    reg = ToolRegistry()

    @reg.tool(name="custom_tool_a", description="Custom tool A")
    def tool_a():
        return "a"

    @reg.tool(name="custom_tool_b", description="Custom tool B")
    def tool_b():
        return "b"

    @reg.tool(name="final_answer", description="Final answer")
    def final_answer():
        return "done"

    reg._base_unlocked.update({"custom_tool_a", "custom_tool_b"})
    reg.unlock_tool("custom_tool_a")
    reg.unlock_tool("custom_tool_b")
    reg.unlock_tool("final_answer")

    tools = reg.get_litellm_tools()
    names = {t["function"]["name"] for t in tools}
    assert "custom_tool_a" in names
    assert "custom_tool_b" in names
    assert "final_answer" in names

    # Disable custom_tool_a
    reg.disable_tool("custom_tool_a")
    tools_after = reg.get_litellm_tools()
    names_after = {t["function"]["name"] for t in tools_after}
    assert "custom_tool_a" not in names_after
    assert "custom_tool_b" in names_after
    assert "final_answer" in names_after
