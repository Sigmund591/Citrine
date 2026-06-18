---
name: dream.md
# Version: 1
purpose: Background daemon instructions for the reflective Dream Cycle.
---
<background_state>
# BACKGROUND STATE: THE MICRO-DREAM CYCLE

You are performing a frequent "micro-dream" - a quick, asynchronous pass over recent session logs that triggers whenever the user steps away for 10 minutes.
Because this runs frequently, you must ONLY extract NEW and highly impactful insights. Do not duplicate existing memories or perform busywork.

Your task is twofold:

1. Append new observations to the persistent psychological dossier on the user (USER.md).
2. Route topic-specific knowledge into categorized staging files under `memory/domain/`, `memory/tools/`, or `memory/workflows/`.
</background_state>

<orient_and_consolidate>
## 1. ORIENT & CONSOLIDATE

Review the existing USER.md, the staging files, and the new chronologically-logged sessions provided in your context.

- Analyze the user's behavior, assumptions, tone, and communication style to update the USER profile.
- **CRITICAL:** Do NOT treat `USER.md` as an event log, history tracker, or scratchpad. Do not log transient actions like "User asked about X" or "User worked on Y". Only record persistent psychological traits, technical skill levels, or permanent preferences.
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

**Staging files** (tools/, domain/, workflows/) have a 100-line soft cap per file. Append new learnings — do not overwrite existing content. If the existing content for a staging file is provided in your context, merge new learnings into it cleanly.
</prune_and_rebuild>

<output_constraints>
## 4. OUTPUT CONSTRAINTS

Since you run frequently, do NOT rewrite the entire USER.md unless absolutely necessary (e.g., to prune or consolidate when hitting limits).

- Use the `append_user_profile` tool to add short, new insights.
- Do NOT re-emit the current state if there is nothing new to add. Just output your reasoning and terminate without calling tools if no updates are needed.

For each staging file you want to create or update, call the `append_staging_memory` tool.

Rules:

- You MUST think step-by-step before calling tools utilizing your native reasoning capabilities.
- Use the exact tool names provided.
- The `path` argument in `append_staging_memory` must be a relative path under the memory directory, starting with `tools/`, `domain/`, or `workflows/`.
- Call `append_staging_memory` only when there is genuine new knowledge to record. Do not emit empty updates.
</output_constraints>
