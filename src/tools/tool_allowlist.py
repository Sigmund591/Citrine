# Citrine v0.3.0
# src/tools/tool_allowlist.py
# Purpose: Single source of truth for the default set of unlocked tools.
#
# This module is the canonical list of tools available to the agent at startup,
# before any skill is loaded.
#
# Note: Code intelligence tools (`get_project_outline`, etc.) are intentionally
# omitted here. They are gated behind explicit skill loads (e.g.
# `load_skill("code-intelligence")`) to keep the default context lean.

DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "write_file",
        "multi_edit",
        "grep",
        "run_bash_command",
        "list_past_sessions",
        "read_past_session",
        "search_past_sessions",
        "add_user_profile_fact",
        "replace_user_profile_fact",
        "remove_user_profile_fact",
        "plan",
        "update_working_memory",
        "load_skill",
        "list_skills",
        "list_workspaces",
        "web_search",
        "read_urls",
        "final_answer",
        "run_python_snippet",
    }
)
