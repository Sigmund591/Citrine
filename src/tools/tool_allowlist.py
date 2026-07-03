# Citrine v0.1.0
# src/tools/tool_allowlist.py
# Version: 1
# Purpose: Single source of truth for the default set of unlocked tools.
#
# This module is the canonical list of tools available to the agent at startup,
# before any skill is loaded. It is imported by both:
#   - tool_executor.py (_LegacyRegistryProxy, used at boot and before MCP connects)
#   - mcp_server.py (marks non-allowlisted tools as [LOCKED] at server init)
#
# Having two separate copies of this set was the root cause of subtle drift bugs
# where mcp_server.py and the main process disagreed on which tools were locked.

DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset(
    {
        "file_system_op",
        "session_manager",
        "remember_fact",
        "update_scratchpad",
        "list_skills",
        "load_skill",
        "list_workspaces",
        "codebase_search",
        "sync_semantic_index",
        "get_env",
        "web_search",
        "fetch_urls",
        "final_response",
        "run_python_snippet",
    }
)
