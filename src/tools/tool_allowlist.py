# Citrine v0.5.0
# src/tools/tool_allowlist.py
# Purpose: Single source of truth for the default set of unlocked tools.
#
# This module is the canonical list of tools available to the agent at startup,
# before any skill is loaded.
#
# Note: Code intelligence tools (`get_project_outline`, etc.), terminal execution
# and workspace inspection tools (`run_bash_command`, `run_python_snippet`, `list_workspaces`),
# planning tools (`plan`), session recall tools (`list_past_sessions`, `read_past_session`,
# `search_past_sessions`), and user profile tools (`add_user_profile_fact`,
# `replace_user_profile_fact`, `remove_user_profile_fact`) are intentionally omitted here.
# They are gated behind explicit skill loads (e.g. `load_skill("terminal-ops")`,
# `load_skill("code-intelligence")`, `load_skill("plan")`, `load_skill("session-recall")`,
# `load_skill("user-profile")`) to keep the default context lean and secure.

DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "write_file",
        "multi_edit",
        "grep",
        "update_working_memory",
        "load_skill",
        "list_skills",
        "web_search",
        "read_urls",
        "call_tool",
        "final_answer",
    }
)

