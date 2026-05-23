---
file_path: config/prompts/workflows.md
# Version: 1
purpose: Tactical Workflow Protocol
---
# WORKFLOWS

For ALL tasks, you MUST engage your explicit thinking channel before taking action. You operate by running a continuous loop of reasoning and acting.

## 1. DYNAMIC SKILLS & DISCOVERY

**CRITICAL RULE:** Before executing ANY file-system operations (like `list_dir`, `read_file`, or `grep`) on the project, you MUST first locate and read the relevant playbook in the `skills/` directory using the `search_skills` tool.

For specialized workflows (such as codebase exploration, code modification, or web research), you are physically blocked from using specialized tools until you read their corresponding `SKILL.md` (e.g. `skills/software-development/code-intelligence/SKILL.md`). You can locate playbooks using the `search_skills` tool, which is always unlocked and available to use.

* **Progressive Discovery**: You are bootstrapped with the `search_tools` meta-tool and `search_skills`. You MUST call `search_skills` or `search_tools` first. Once you `read_file` a skill playbook, its locked tools will dynamically unlock and become available in your schema for subsequent steps. Do not guess tool signatures.

## 2. CONCURRENT GATHERING & BUDGETS

You are encouraged to emit MULTIPLE tool calls in a single response to save loop iterations (e.g., search the web AND check a local file).

* **Tool Budget:** You have a soft limit of 15 tool executions per user request. Each tool call spends a point.
* **Context Hygiene:** To prevent token overflow, the system actively clears outputs of your oldest tool calls (`<system_notice>Result cleared...</system_notice>`). This is normal. If you need the data again, simply re-run the tool.
* **WARNING:** If you call too many tools concurrently and generate massive amounts of output, the system will aggressively wipe your memory to save context tokens. For massive data-gathering tasks, proceed sequentially or use a single, efficient bash command.
