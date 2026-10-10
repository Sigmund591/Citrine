# Citrine
# tests/core/test_show_prompt.py
# Purpose: Verify scripts/show_prompt.py CLI execution, tool filtering, mode restrictions, and JSON wire outputs.

import json
import subprocess
import sys

from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT, get_sessions_dir

PYTHON_BIN = sys.executable
SCRIPT_PATH = INSTALL_DIR / "scripts" / "show_prompt.py"


def test_show_prompt_help():
    """Verify show_prompt.py exits 0 on --help."""
    res = subprocess.run(
        [PYTHON_BIN, str(SCRIPT_PATH), "--help"],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "Citrine Turn 1 Wire Inspector" in res.stdout or "--goal" in res.stdout


def test_show_prompt_json_output():
    """Verify show_prompt.py --json emits valid JSON wire payload."""
    res = subprocess.run(
        [PYTHON_BIN, str(SCRIPT_PATH), "--json", "--goal", "Testing show_prompt"],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert "model" in payload
    assert "backend" in payload
    assert "messages" in payload
    assert len(payload["messages"]) >= 2
    assert "tools" in payload
    assert "token_budget" in payload
    assert payload["token_budget"]["total_turn_1_tokens"] > 0
    assert "Testing show_prompt" in payload["messages"][1]["content"]


def test_show_prompt_chat_mode_tool_filter():
    """Verify chat mode restricts tools to final_answer and web_search."""
    res = subprocess.run(
        [PYTHON_BIN, str(SCRIPT_PATH), "--json", "--mode", "chat"],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    tool_names = [t["function"]["name"] for t in payload["tools"]]
    assert set(tool_names).issubset({"final_answer", "web_search"})


def test_show_prompt_specific_tool_filter():
    """Verify --tool filters tool schemas to only the targeted tool."""
    res = subprocess.run(
        [PYTHON_BIN, str(SCRIPT_PATH), "--json", "--tool", "read_file"],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert len(payload["tools"]) == 1
    assert payload["tools"][0]["function"]["name"] == "read_file"


def test_show_prompt_custom_model_resolution():
    """Verify --model resolves backend and active model accurately."""
    res = subprocess.run(
        [
            PYTHON_BIN,
            str(SCRIPT_PATH),
            "--json",
            "--model",
            "gpt-4o",
        ],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["model"] == "gpt-4o"
    assert payload["backend"] == "openai"


def test_show_prompt_ephemeral_cleanup():
    """Verify preview session directories are cleaned up after execution."""
    res = subprocess.run(
        [PYTHON_BIN, str(SCRIPT_PATH), "--tools", "none", "--no-system", "--no-user"],
        cwd=WORKSPACE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0

    sessions_dir = get_sessions_dir(WORKSPACE_ROOT)
    if sessions_dir.exists():
        previews = list(sessions_dir.glob("preview_*"))
        assert len(previews) == 0, f"Found lingering preview sessions: {previews}"
