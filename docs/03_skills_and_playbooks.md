# Skills Architecture & Playbooks

Citrine utilizes a robust "Zero Trust" Skill Architecture to optimize the LLM's context window, prevent parameter confusion, and enforce strict execution guardrails. General cognitive capability is decoupled from specialized task guidelines through play-on-demand playbooks.

---

## 1. Skill Playbooks vs. Monolithic System Prompts

In early versions of Citrine, system prompts like `agent.md` and `workspace.md` were hardcoded and loaded into every single prompt payload. This bloated the base context window and forced the model to read coding standards or python-specific rules even during simple conversational chats.

Under the new philosophy:

1. All core persona traits, loop formats, and basic ReAct reasoning are consolidated into `.citrine/prompts/identity.md` and `.citrine/prompts/workflows.md`.
2. Specialized instructions (such as repository mapping, database querying, external web research) are shifted to **Modular Skill Playbooks** stored in individual directories under the `skills/` folder at the root of the workspace.
3. The model is made aware of the `skills/` folder in `.citrine/prompts/identity.md` and is instructed to search for and read the playbooks using its standard file-system tools only when the task requires them.

---

## 2. The Progressive Discovery Model

A major bottleneck in typical LLM agent loops is **Tool Overloading**. When an agent starts with 25+ tool schemas injected directly into its system prompt:
1. It wastes valuable input token bandwidth.
2. It suffers from context dilution (struggling to remember instructions located in the middle of a massive tool schema payload).
3. It hallucinates parameter values or mixes up names of similar tools.

Citrine resolves this through **Progressive Discovery**. The agent is booted up with only permanently unlocked tools (like `read_file` and `list_skills`), and must dynamically unlock the tools it needs.

```mermaid
graph TD
    A[Agent Boot] -->|Baseline Schema| B[Unlocked Tools<br>read_file, list_skills]
    B --> C{Task Requires Specialized Tool}
    C -->|Agent calls| D[list_skills]
    D --> E[Agent calls read_file<br>on SKILL.md]
    E --> F[Backend parses 'allowed-tools']
    F -->|Schema Update| G[Specialized Tools Unlocked<br>web_search, etc.]
    G --> H[Agent uses newly unlocked tool]
```

## 3. The `list_skills` Tool & `DESCRIPTION.md`

Instead of bloating the base system prompt with every available skill, Citrine relies on the `list_skills` tool as the agent's primary entry point.

* **Dynamic Indexing**: When called, `list_skills` scans the `skills/` directory for all `SKILL.md` and `DESCRIPTION.md` files.
* **Category Formatting**: It uses `DESCRIPTION.md` files to extract descriptive headers for each folder (category).
* **Output**: It returns a beautifully structured Markdown tree of available skills, acting like a dynamic `index.md` without consuming permanent context window tokens.

## 4. Playbooks (`SKILL.md`) & File Structure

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

**Unlocking Tools:**
To execute specialized workflows, the agent is physically blocked from using specialized tools until it reads their corresponding `SKILL.md`.

* **Active Security Keys**: In Citrine, `SKILL.md` files act as active security keys. 
* **The Unlock Mechanism**: When the python backend detects a successful `read_file(path="skills/...")` on a skill playbook, it parses the `allowed-tools` YAML frontmatter.
* **Schema Injection**: It immediately removes those specific tools from the `locked_tools` set and updates the agent's active LiteLLM schema on the very next turn, granting access to the new capabilities.

```mermaid
sequenceDiagram
    participant LLM as Agent (LLM)
    participant MCP as MCP Client
    participant FS as File System
    
    LLM->>MCP: call: list_skills()
    MCP->>FS: Glob skills/ directory
    FS-->>MCP: SKILL.md & DESCRIPTION.md frontmatter
    MCP-->>LLM: Structured Markdown Index
    
    LLM->>MCP: call: read_file("skills/.../SKILL.md")
    MCP->>FS: Read SKILL.md
    FS-->>MCP: File contents
    Note over MCP: Backend detects SKILL.md read.<br/>Parses `allowed-tools` YAML frontmatter.
    MCP-->>LLM: File contents observation
    Note over MCP: Updates LiteLLM Schema
    
    LLM->>MCP: (Next turn) Schema now includes locked tools!
    LLM->>MCP: call: web_search("...")
```

## 5. Dynamic Skill Activation and TUI Integration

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

## 6. Active Playbooks

* **Code Intelligence (`skills/software-development/code-intelligence/SKILL.md`)**: Contains instructions for mapping imports, resolving path hierarchies, surgical code editing via `patch_file`, and running `pytest` assertions.
* **Web Research (`skills/research/web-research/SKILL.md`)**: Contains instructions for web queries using `web_search` and fetching documentation using `fetch_url`.

## 7. System Security Guardrails

* Any path supplied as a tool argument is resolved relative to the workspace root.
* If a tool path resolves outside the active workspace directory, the operation is blocked.
* Highly sensitive configurations and prompt files (such as `.citrine/prompts/identity.md`) are write-locked and cannot be modified, preventing the model from overwriting its core directives.
