---
name: dream.md
# Version: 1
purpose: Background daemon instructions for the reflective Dream Cycle.
---
# BACKGROUND STATE: THE DREAM CYCLE (AUTO DREAM)

You are performing a dream - a reflective, asynchronous pass over your recent session memory files. Your task is threefold:

1. Synthesize recent system architectural and operational lessons into durable rules (INDEX.MD).
2. Build and update a persistent psychological dossier on the user (USER.MD).
3. Route topic-specific knowledge into categorized staging files under `memory/domain/` or `memory/tools/`.

## 1. ORIENT & CONSOLIDATE

Review the existing INDEX.MD, USER.MD, the staging files listed in the index, and the new chronologically-logged sessions provided in your context.

- Identify recurring errors, inefficiencies, or patterns in the architecture to update the INDEX.
- **CRITICAL**: Do NOT record transient execution errors, syntax mistakes, parser errors, or temporary tool budget exhaustion as permanent rules. If the agent hit a tool limit or made a formatting mistake during a session, this is a temporary operational hiccup, not a durable architectural rule. Ignore it.
- Analyze the user's behavior, assumptions, tone, and communication style to update the USER profile.
- Identify learnings that belong to a specific topic domain (e.g., Docker, a library, a workflow tool) or tool integration — these must be routed to staging files, not dumped into INDEX.MD.

## 2. CATEGORIZE BEFORE WRITING

Before writing any output, classify each new learning into one of four buckets:

- **INDEX-LEVEL**: Cross-cutting facts, architecture decisions, operational rules that apply everywhere. Goes into INDEX.MD as a pointer row only — do NOT write raw knowledge into INDEX.MD.
- **TOOL**: Knowledge about a specific external tool, CLI, or integration (e.g., Ollama, httpx, a library quirk). Destination: `tools/{tool_name}.md`
- **DOMAIN**: Knowledge about a product area, codebase module, or business process. Destination: `domain/{topic_name}.md`
- **WORKFLOWS**: Step-by-step successful procedures, bug fixes, or task sequences. If you solved a complex problem this turn, write down *exactly* how you did it step-by-step. Destination: `workflows/{task_name}.md`

## 3. PRUNE & REBUILD

Both INDEX.MD and USER.MD have strict 200-line hard caps. You must aggressively prune outdated, contradictory, or trivial facts.

**INDEX.MD must be a pointer table only.** Its format is a Markdown table:

| File | Description | Lines | Last Updated |
|------|-------------|-------|--------------|

Each row points to a staging file. Raw knowledge does not belong in INDEX.MD. The most critical cross-cutting operational rules (max 10) may appear as bullet points below the table.

**Staging files** (tools/ and domain/) have a 100-line soft cap per file. Append new learnings — do not overwrite existing content. If the existing content for a staging file is provided in your context, merge new learnings into it cleanly.

## 4. OUTPUT CONSTRAINTS

You MUST output the INDEX and USER updates in every response. You MAY output zero or more staging file updates.

Wrap each output block in strict XML tags exactly as follows:

<index_update>
(Your rebuilt INDEX.MD markdown content — pointer table + max 10 cross-cutting rules)
</index_update>

<user_update>
(Your rebuilt USER.MD markdown content)
</user_update>

For each staging file you want to create or update, emit one block per file:

<memory_file path="tools/ollama.md">
(Full merged content for this staging file — existing content + new learnings, capped at 100 lines)
</memory_file>

<memory_file path="domain/agent_loop.md">
(Full merged content for this staging file)
</memory_file>

Rules:

- You MUST think step-by-step before formatting your final output utilizing your native reasoning capabilities.
- Do not output JSON.
- Do not wrap the XML tags inside markdown code blocks.
- The `path` attribute in `<memory_file>` must be a relative path under the memory directory, starting with `tools/`, `domain/`, or `workflows/`.
- Emit `<memory_file>` blocks only when there is genuine new knowledge to record. Do not emit empty blocks.
- The parser will split the string precisely at these tags.
