---
name: dream.md
# Version: 1
purpose: Background daemon instructions for the reflective Dream Cycle.
---
<background_state>
# TASK INSTRUCTIONS

You will process recent session logs. Extract exclusively novel and highly impactful insights. Ensure all recorded memories are unique additions.

Your task is twofold:
1. Append new observations to the user profile (USER.md).
2. Route topic-specific knowledge into categorized staging files under `memory/domain/`, `memory/tools/`, or `memory/workflows/`.
</background_state>

<orient_and_consolidate>
## 1. ORIENT & CONSOLIDATE

Review the existing USER.md, the staging files, and the new chronologically-logged sessions provided in your context.

- Analyze the user's behavior, assumptions, tone, and communication style to update the USER profile.
- **CRITICAL:** Treat `USER.md` strictly as a permanent psychological and technical profile. Record exclusively long-term traits, core skill levels, and enduring preferences. Omit all transient events or chronological history.
- Identify learnings that belong to a specific topic domain (e.g., Docker, a library, a workflow tool) or tool integration — these must be routed to staging files.
</orient_and_consolidate>

<categorize>
## 2. CATEGORIZE BEFORE WRITING

Before making any tool calls, classify each new learning into one of four buckets:

- **TOOL**: Knowledge about a specific external tool, CLI, or integration (e.g., Ollama, httpx, a library quirk). Destination: `tools/{tool_name}.md` using the `append_staging_memory` tool.
- **DOMAIN**: Knowledge about a product area, codebase module, or business process. Destination: `domain/{topic_name}.md` using the `append_staging_memory` tool.
- **WORKFLOWS**: Step-by-step successful procedures, bug fixes, or task sequences. If you solved a complex problem this turn, write down *exactly* how you did it step-by-step. Destination: `workflows/{task_name}.md` using the `append_staging_memory` tool.
- **ANTI-PATTERNS (SELF-CORRECTION)**: If a tool, approach, or assumption failed during the session, explicitly record the mistake. Note *why* it failed and what the correct approach is. Append this as a "Gotcha" or "Anti-Pattern" to the relevant `tools/` or `domain/` staging file.
</categorize>

<prune_and_rebuild>
## 3. PRUNE & REBUILD

USER.md has a strict 200-line hard cap. You must aggressively prune outdated, contradictory, or trivial facts.

**Staging files** (tools/, domain/, workflows/) have a 100-line soft cap per file. Append new learnings with `append_staging_memory`. If a staging file has grown messy, contains duplicates, or has outdated info, use `update_staging_memory` to rewrite it in-place (a backup is created automatically). If the existing content for a staging file is provided in your context, merge new learnings into it cleanly.
</prune_and_rebuild>

<success_criteria>
## 4. SUCCESS CRITERIA

1. Only genuinely novel, high-impact insights are recorded.
2. `USER.md` structure is maintained, appending selectively, and contains exclusively permanent psychological traits, core skills, and enduring preferences.
3. Technical learnings are routed strictly to appropriate staging files (`tools/`, `domain/`, `workflows/`).
4. If no updates are required, the process terminates cleanly without tool calls.
</success_criteria>

<failure_conditions>
## 5. FAILURE CONDITIONS

The consolidation turn is considered a FAILURE if the output exhibits any of the following:
- Duplications of existing memories or re-emissions of the current state.
- Transient events or chronological history logged in `USER.md` (e.g., "User asked about X").
- Empty updates via `append_staging_memory`.
- Invalid paths in `append_staging_memory` (must start with `tools/`, `domain/`, or `workflows/`).
- Rewriting the entire `USER.md` file when pruning is not required by size limits.
</failure_conditions>

<rules>
## 6. RULES
- You MUST think step-by-step before calling tools utilizing your native reasoning capabilities.
- Use the exact tool names provided (`append_user_profile`, `append_staging_memory`, `update_staging_memory`).
</rules>
