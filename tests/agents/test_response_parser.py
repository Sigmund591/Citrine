# Citrine
# tests/agents/test_response_parser.py
# Purpose: Unit tests for next-steps extraction, leaked tool tag stripping,
#          and raw response sanitization.

from src.agents.response_parser import (
    _parse_list_payload,
    extract_suggested_next_steps_and_clean,
)


def test_empty_input():
    cleaned, steps = extract_suggested_next_steps_and_clean("")
    assert cleaned == ""
    assert steps == []


def test_fenced_final_answer_json():
    raw = (
        "Here is the result.\n\n"
        "```final_answer\n"
        '{"content": "Completed successfully.", "next_steps": ["Step A", "Step B"]}\n'
        "```"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Here is the result."
    assert steps == ["Step A", "Step B"]


def test_fenced_final_answer_no_prior_text():
    raw = (
        '```json\n{"content": "Standalone answer", "steps": ["Step 1", "Step 2"]}\n```'
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Standalone answer"
    assert steps == ["Step 1", "Step 2"]


def test_xml_next_steps_leakage():
    raw = (
        "Refactoring done.\n\n"
        "<tool_call>\n"
        "<function=next_steps>\n"
        '{"next_steps": ["Verify build", "Run tests"]}\n'
        "</tool_call>"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Refactoring done."
    assert steps == ["Verify build", "Run tests"]


def test_python_next_steps_assignment():
    raw = (
        "Implementation complete.\n"
        "next_steps = ['Option 1', 'Option 2', 'Option 3', 'Option 4']"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Implementation complete."
    # Capped at 3 steps
    assert steps == ["Option 1", "Option 2", "Option 3"]


def test_bare_json_at_end():
    raw = 'Here is the plan.\n{"next_steps": ["Deploy", "Monitor"]}'
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Here is the plan."
    assert steps == ["Deploy", "Monitor"]


def test_markdown_header_next_steps():
    raw = (
        "All tests pass.\n\n### Suggested Next Steps\n1. Merge branch\n2. Tag release\n"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert "All tests pass." in cleaned
    assert steps == ["Merge branch", "Tag release"]


def test_closing_choice_question():
    raw = (
        "The file was created.\n"
        "Would you like to run the test suite, or view the git diff?"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert "The file was created." in cleaned
    assert steps == ["Run the test suite", "View the git diff"]


def test_leaked_tool_tags_stripped():
    raw = (
        "Hello <function=test> world </function> and <parameter=foo> more </parameter>"
    )
    cleaned, _ = extract_suggested_next_steps_and_clean(raw)
    assert "<" not in cleaned and ">" not in cleaned
    assert "Hello  world  and  more" in cleaned


def test_parse_list_payload_variants():
    assert _parse_list_payload("") == []
    assert _parse_list_payload("   ") == []
    # Dict with next_steps
    assert _parse_list_payload('{"next_steps": ["A", "B"]}') == ["A", "B"]
    # Dict with steps
    assert _parse_list_payload('{"steps": ["X", "Y"]}') == ["X", "Y"]
    # List directly
    assert _parse_list_payload('["Item 1", "Item 2"]') == ["Item 1", "Item 2"]
    # Python literal fallback
    assert _parse_list_payload("['Py 1', 'Py 2']") == ["Py 1", "Py 2"]
    # Unquoted bracket fallback
    assert _parse_list_payload("['quoted1', 'quoted2']") == ["quoted1", "quoted2"]


def test_outer_markdown_block_unwrapping():
    # Outer ```markdown block with internal code block and headings
    raw = (
        "```markdown\n"
        "# Project Title\n\n"
        "## Architecture\n\n"
        "```\n"
        "┌─────────┐\n"
        "│ System  │\n"
        "└─────────┘\n"
        "```\n\n"
        "### Details\n"
        "End of report.\n"
        "```"
    )
    cleaned, _ = extract_suggested_next_steps_and_clean(raw)
    assert cleaned.startswith("# Project Title")
    assert "```\n┌─────────┐\n│ System  │\n└─────────┘\n```" in cleaned
    assert cleaned.endswith("End of report.")

