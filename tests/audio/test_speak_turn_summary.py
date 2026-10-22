# Citrine
# tests/audio/test_speak_turn_summary.py
# Purpose: Unit tests for Antigravity TTS lifecycle hook and summary extractor.

import json
from pathlib import Path

from scripts.speak_turn_summary import (
    extract_summary_text,
    find_last_response_from_transcript,
    prepare_speech_text,
)


def test_prepare_speech_text_full_preserves_all_sections():
    content = """
    Here is an explanation of the work.

    ### 1. First Section
    First section content.

    ### 2. Second Section
    Second section content.

    ### 3. Third Section
    Third section content.
    """
    text = prepare_speech_text(content, brief=False)
    assert "1. First Section" in text
    assert "2. Second Section" in text
    assert "3. Third Section" in text


def test_prepare_speech_text_brief_with_designated_section():
    content = """
    Here is an explanation of the work.

    ### Summary of Changes
    - Refactored audio service.
    - Updated routing and test coverage.

    ### Details
    More detailed text here.
    """
    summary = prepare_speech_text(content, brief=True)
    assert "Summary of Changes" in summary
    assert "Refactored audio service" in summary
    assert "Details" not in summary


def test_extract_summary_strips_code_blocks():
    content = """
    Refactor complete.

    ```python
    def unused_function():
        pass
    ```

    All unit tests passed cleanly.
    """
    summary = extract_summary_text(content)
    assert "Refactor complete" in summary
    assert "All unit tests passed cleanly" in summary
    assert "def unused_function" not in summary


def test_find_last_response_from_transcript(tmp_path: Path):
    transcript_file = tmp_path / "transcript.jsonl"
    entries = [
        {"source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "hello"},
        {
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "content": "",
            "tool_calls": [{"name": "run_command", "args": {}}],
        },
        {"source": "MODEL", "type": "RUN_COMMAND", "status": "DONE", "content": "ok"},
        {
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "content": "Final task summary response.",
            "tool_calls": [],
        },
    ]
    with open(transcript_file, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")

    result = find_last_response_from_transcript(str(transcript_file))
    assert result == "Final task summary response."
