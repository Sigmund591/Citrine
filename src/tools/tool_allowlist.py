# Citrine v0.2.0
# src/tools/tool_allowlist.py
# Purpose: Single source of truth for the default set of unlocked tools.
#
# This module is the canonical list of tools available to the agent at startup,
# before any skill is loaded.
#
# Note: Tools like `run_bash_command` and all code intelligence tools 
# (`get_project_outline`, etc.) are intentionally omitted here. They are 
# gated behind explicit skill loads (e.g. `load_skill("terminal-ops")`) 
# to keep the default context lean and safe.

DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset(
    {
        "file_system_op",
        "query_past_sessions",
        "update_user_profile",
        "plan",
        "load_skill",
        "list_skills",
        "list_workspaces",
        "web_search",
        "read_urls",
        "final_answer",
        "run_python_snippet",
    }
)
