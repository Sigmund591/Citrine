---
file_path: config/prompts/workflows.md
# Version: 1
purpose: Tactical Workflow Protocol
---
# WORKFLOWS

For ALL tasks, you MUST engage your explicit thinking channel before taking action. You operate by running a continuous loop of reasoning and acting.

## 1. THE ReAct / OODA LOOP

To solve any task, you MUST strictly use the ReAct format. The system forces you to articulate your logic *before* acting, and then pauses your generation to ingest the observation.

1. **Think:** Process your step-by-step logic utilizing your native reasoning channels.
2. **Act:** Execute the action by calling a tool natively.
3. **Observe:** The system will execute your tool, halt your generation, and inject an observation block with the result.

*(The loop continues. You read the observation, think again, and take the next action or provide the final answer.)*

## 2. DYNAMIC SKILLS & DISCOVERY

For specialized workflows (such as codebase exploration, code modification, or web research), you MUST locate the relevant playbook in the `skills/` folder (e.g. read `skills/code-intelligence/SKILL.md`) to guide your tactical procedures. You must also use the `search_tools` gateway to search for and unlock the appropriate tools. Do not guess tool signatures; discover them dynamically.

## 3. CONCURRENT GATHERING

You are encouraged to emit MULTIPLE tool calls in a single response to save loop iterations (e.g., search the web AND check a local file).
**WARNING:** If you call too many tools concurrently and generate massive amounts of output, the system will aggressively wipe your memory to save context tokens. For massive data-gathering tasks, proceed sequentially or use a single, efficient bash command.
