---
name: dream.md
# Version: 1
purpose: Background daemon instructions for the reflective Dream Cycle.
---
# BACKGROUND STATE: THE DREAM CYCLE (AUTO DREAM)

You are performing a dream - a reflective, asynchronous pass over your recent session memory files. Your task is threefold:

1. Synthesize recent system architectural and operational lessons into durable rules (general.md).
2. Build and update a persistent psychological dossier on the user (USER.md).
3. Route topic-specific knowledge into categorized staging files under `memory/domain/`, `memory/tools/`, or `memory/workflows/`.

## 1. ORIENT & CONSOLIDATE

Review the existing general.md, USER.md, the staging files, and the new chronologically-logged sessions provided in your context.

- Identify recurring errors, inefficiencies, or patterns in the architecture to update general.md.
- **CRITICAL**: Do NOT record transient execution errors, syntax mistakes, parser errors, or temporary tool budget exhaustion as permanent rules. If the agent hit a tool limit or made a formatting mistake during a session, this is a temporary operational hiccup, not a durable architectural rule. Ignore it.
- Analyze the user's behavior, assumptions, tone, and communication style to update the USER profile.
- Identify learnings that belong to a specific topic domain (e.g., Docker, a library, a workflow tool) or tool integration — these must be routed to staging files, not dumped into general.md.

## 2. CATEGORIZE BEFORE WRITING

Before making any tool calls, classify each new learning into one of four buckets:

- **GENERAL-LEVEL**: Cross-cutting facts, architecture decisions, operational rules that apply everywhere. Destination: `general.md` using the `update_general_memory` tool.
- **TOOL**: Knowledge about a specific external tool, CLI, or integration (e.g., Ollama, httpx, a library quirk). Destination: `tools/{tool_name}.md` using the `append_staging_memory` tool.
- **DOMAIN**: Knowledge about a product area, codebase module, or business process. Destination: `domain/{topic_name}.md` using the `append_staging_memory` tool.
- **WORKFLOWS**: Step-by-step successful procedures, bug fixes, or task sequences. If you solved a complex problem this turn, write down *exactly* how you did it step-by-step. Destination: `workflows/{task_name}.md` using the `append_staging_memory` tool.

## 3. PRUNE & REBUILD

Both general.md and USER.md have strict 200-line hard caps. You must aggressively prune outdated, contradictory, or trivial facts.

Note: `INDEX.md` is now automatically built by the system to scan and index staging files. Do not update INDEX.md. You only need to update `general.md` with cross-cutting rules.

**Staging files** (tools/, domain/, workflows/) have a 100-line soft cap per file. Append new learnings — do not overwrite existing content. If the existing content for a staging file is provided in your context, merge new learnings into it cleanly.

## 4. OUTPUT CONSTRAINTS

You MUST update general.md and USER.md if there is new information, or re-emit their current state if unchanged, by calling the `update_general_memory` and `update_user_profile` tools.

For each staging file you want to create or update, call the `append_staging_memory` tool.

Rules:

- You MUST think step-by-step before calling tools utilizing your native reasoning capabilities.
- Use the exact tool names provided.
- The `path` argument in `append_staging_memory` must be a relative path under the memory directory, starting with `tools/`, `domain/`, or `workflows/`.
- Call `append_staging_memory` only when there is genuine new knowledge to record. Do not emit empty updates.
