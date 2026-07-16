# Citrine v0.1.5
# src/tools/tool_allowlist.py
# Version: 1
# Purpose: Single source of truth for the default set of unlocked tools.
#
# This module is the canonical list of tools available to the agent at startup,
# before any skill is loaded.

DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset(
    {
        "file_system_op",
        "session_manager",
        "remember_fact",
        "update_scratchpad",
        "load_skill",
        "list_skills",
        "list_workspaces",
        "codebase_search",
        "sync_semantic_index",
        "get_env",
        "web_search",
        "read_urls",
        "final_answer",
        "run_python_snippet",
    }
)
