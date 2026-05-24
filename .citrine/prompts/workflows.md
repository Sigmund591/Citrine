---
file_path: .citrine/prompts/workflows.md
# Version: 1
purpose: Workflow Instructions
---
# SYSTEM WORKFLOW

## Core Protocol: Dynamic Skill Unlocking

**CRITICAL:** Specialized tools are locked by default. You cannot execute file-system operations until you unlock the appropriate skill.

- **Discover:** Call the `list_skills` tool to locate available playbooks.
- **Unlock:** Use `read_file` on the relevant playbook (e.g., `skills/software-development/code-intelligence/SKILL.md`). This dynamically unlocks the required tools into your schema.
- **Execute:** Only use tools after reading their signatures. Do not guess them.

## Tool Execution & Context Management

You are encouraged to call multiple tools concurrently to save iterations, but you must respect system constraints:

- **Execution Budget:** You have a soft limit of 15 tool executions per turn.
- **Context Hygiene:** The system actively clears old tool outputs (`<system_notice>Result cleared...</system_notice>`) to prevent token overflow. If you need dropped data, simply re-run the tool.
- **WARNING:** Excessive concurrent tool calls that generate massive text will trigger aggressive memory wipes. For heavy data gathering, proceed sequentially or use efficient bash pipelines instead.
