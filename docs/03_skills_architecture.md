# Skills Architecture & Progressive Discovery

Citrine utilizes a robust "Zero Trust" Skill Architecture to optimize the LLM's context window, prevent parameter confusion, and enforce strict execution guardrails.

---

## 1. The Progressive Discovery Model

A major bottleneck in typical LLM agent loops is **Tool Overloading**. When an agent starts with 25+ tool schemas injected directly into its system prompt:
1. It wastes valuable input token bandwidth.
2. It suffers from context dilution (struggling to remember instructions located in the middle of a massive tool schema payload).
3. It hallucinates parameter values or mixes up names of similar tools.

Citrine v0.0.5 resolves this through **Progressive Discovery**. The agent is booted up with only permanently unlocked tools (like `read_file` and `list_skills`), and must dynamically unlock the tools it needs.

## 2. The `list_skills` Tool & `DESCRIPTION.md`

Instead of bloating the base system prompt with every available skill, Citrine relies on the `list_skills` tool as the agent's primary entry point.

* **Dynamic Indexing**: When called, `list_skills` scans the `skills/` directory for all `SKILL.md` and `DESCRIPTION.md` files.
* **Category Formatting**: It uses `DESCRIPTION.md` files to extract descriptive headers for each folder (category).
* **Output**: It returns a beautifully structured Markdown tree of available skills, acting like a dynamic `index.md` without consuming permanent context window tokens.

## 3. Playbooks (`SKILL.md`) & Unlocking Tools

To execute specialized workflows (e.g., codebase exploration, code modification, or web research), the agent is physically blocked from using specialized tools until it reads their corresponding `SKILL.md`.

* **Active Security Keys**: In Citrine, `SKILL.md` files act as active security keys. 
* **The Unlock Mechanism**: When the python backend detects a successful `read_file(path="skills/...")` on a skill playbook, it parses the `allowed-tools` YAML frontmatter.
* **Schema Injection**: It immediately removes those specific tools from the `locked_tools` set and updates the agent's active LiteLLM schema on the very next turn, granting access to the new capabilities.

## 4. System Security Guardrails

* Any path supplied as a tool argument is resolved relative to the workspace root.
* If a tool path resolves outside the active workspace directory, the operation is blocked.
* Highly sensitive configurations and prompt files (such as `identity.md` and `soul.md`) are write-locked and cannot be modified, preventing the model from overwriting its core directives.
