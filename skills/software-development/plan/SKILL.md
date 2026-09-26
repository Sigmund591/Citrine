---
name: plan
description: "Plan mode: write markdown plan to .citrine/workspace/[session id]/plans/, no exec."
allowed-tools: plan
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [planning, plan-mode, implementation, workflow]
    related_skills: [writing-plans, subagent-driven-development]
---

# Plan Mode

Use this skill when the user wants a plan instead of execution.

## Core behavior

For this turn, you are planning only.

- Do not implement code.
- Do not edit project files except the plan markdown file.
- Do not run mutating terminal commands, commit, push, or perform external actions.
- You may inspect the repo or other context with read-only commands/tools when needed.
- Your deliverable is a markdown plan saved inside the active workspace under `.citrine/workspace/[session id]/plans/`.

## Output requirements

Write a markdown plan that is concrete and actionable.

Include, when relevant:

- Goal
- Current context / assumptions
- Proposed approach
- Step-by-step plan
- Files likely to change
- Tests / validation
- Risks, tradeoffs, and open questions

If the task is code-related, include exact file paths, likely test targets, and verification steps.

## Save location

Save the plan with `write_file` under:

- `.citrine/workspace/[session id]/plans/YYYY-MM-DD_HHMMSS-<slug>.md`

Treat that as relative to the active working directory / backend workspace. Citrine file tools are backend-aware, so using this relative path keeps the plan with the workspace on local and other environments.

If the runtime provides a specific target path, use that exact path.
If not, create a sensible timestamped filename yourself under `.citrine/workspace/[session id]/plans/`.

## Interaction style

- If the request is clear enough, write the plan directly.
- If no explicit instruction accompanies `/plan`, infer the task from the current conversation context.
- If it is genuinely underspecified, ask a brief clarifying question instead of guessing.
- After saving the plan, reply briefly with what you planned and the saved path.

## Tool Documentation
To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`plan`**
- Description: Record a high-level task plan for the session so it is tracked by the planner UI.
- Arguments: `{"content": "string"}`
- Usage: `call_tool(name="plan", arguments={"content": "1. Analyze codebase\n2. Implement changes\n3. Run test suite"})`

