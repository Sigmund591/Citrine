# Modular Skills & Playbooks

Citrine v0.0.6 implements a decoupled, play-on-demand skill architecture. General cognitive capability is separated from specialized task guidelines to preserve model context and keep instructions targeted.

---

## 1. Skill Playbooks vs. Monolithic System Prompts

In early versions of Citrine, system prompts like `agent.md` and `workspace.md` were hardcoded and loaded into every single prompt payload. This bloated the base context window and forced the model to read coding standards or python-specific rules even during simple conversational chats.

Under the new philosophy:

1. All core persona traits, loop formats, and basic OODA reasoning are consolidated into `identity.md` and `workflows.md`.
2. Specialized instructions (such as repository mapping, database querying, external web research) are shifted to **Modular Skill Playbooks** stored in individual directories under the `skills/` folder at the root of the workspace.
3. The model is made aware of the `skills/` folder in `identity.md` and is instructed to search for and read the playbooks using its standard file-system tools only when the task requires them.

---

## 2. Playbook File Structure

Each skill resides in its own sub-folder under a category directory and contains a `SKILL.md` file featuring a structured YAML frontmatter:

```markdown
---
name: code-intelligence
description: Use when investigating codebase structure, mapping out files, reading code symbols, or modifying source code.
allowed-tools: get_file_outline get_imports get_imported_by read_symbol patch_file list_dir run_bash_command
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  author: "Citrine Core"
  version: "1.0.0"
  citrine:
    tags: [codebase, refactoring, navigation, static-analysis, python]
    related_skills: [writing-plans]
---
# Code Intelligence Skill

This skill provides the execution protocols for exploring, understanding, and modifying codebases...
```

* **`name`**: The unique identifier of the skill.
* **`description`**: Explains when the model should read this skill.
* **`allowed-tools`**: Lists the target tools that the model should use search-tools to discover and unlock to execute the playbook instructions.

---

## 3. Dynamic Skill Activation and TUI Integration

When Citrine starts a new turn, the active skill state defaults to `"workflows.md"`, representing a clean baseline. The TUI's left-hand state panel displays `"—"` (empty/default) to indicate no specialized playbook has been loaded into memory.

When the agent executes a `read_file` or `view_file` tool call during its ReAct loop:

1. The orchestrator's success hook intercepts the filepath.
2. If the path matches a skill playbook (e.g. `skills/software-development/code-intelligence/SKILL.md`), it parses the frontmatter or folder name.
3. The orchestrator calls the TUI bridge:

   ```python
   # Inside src/agents/agent_loop.py
   if "skills/" in path_str and path_str.endswith("SKILL.md"):
       skill_name = parts[-2]
       self.ui.set_turn(turn_id, formatted_skill)
   ```

4. The TUI panel dynamically updates to display `"Code Intelligence"`, providing real-time feedback to the user that the agent has loaded the playbook, oriented itself to the specialized guidelines, and unlocked the corresponding capabilities.

---

## 4. Active Playbooks

* **Code Intelligence (`skills/software-development/code-intelligence/SKILL.md`)**: Contains instructions for mapping imports, resolving path hierarchies, surgical code editing via `patch_file`, and running `pytest` assertions.
* **Web Research (`skills/research/web-research/SKILL.md`)**: Contains instructions for web queries using `web_search` and fetching documentation using `fetch_url`.
