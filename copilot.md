# Citrine Assistant & Copilot Guidelines

This document provides architectural context, filesystem layout rules, and development protocols for any AI coding assistant or Copilot working in the Citrine repository.

---

## 1. Codebase Architecture Overview

Citrine is an agentic operating shell built on the **Textual TUI framework** in Python.

* **`main.py`**: The application entry point (Textual TUI interface, status tracking, commands, slash triggers).
* **`src/`**: Core logic split by domain:
  * `agents/`: Contains `agent_loop.py` defining the ReAct agent, OODA execution, and tool execution/truncation logic.
  * `memory/`: Houses `memory_scribe.py` (responsible for turn history logs and workspace isolation) and semantic memory indexers.
  * `tools/`: MCP client managers, AST parsing engines, and built-in filesystem/memory primitives.
  * `ui/`: Custom textual widgets (status bars, input fields, panels) and color/theme rules.
  * `core/`: Schemas, telemetry emitters, and utility modules.
* **`config/prompts/`**: Prompt files (`identity.md`, `workflows.md`, `soul.md`, `dream.md`) that shape Citrine's persona, boundaries, OODA loop, and meta-tool parameters.
* **`skills/`**: Specialized static markdown playbooks (e.g., `skills/software-development/test-driven-development/SKILL.md`) that guide the agent's behavior for specific tasks.

---

## 2. Memory vs. Workspace Directory Conventions

It is critical that you maintain the strict segregation between persistent memory and transient workspace files:

### 🧠 Persistent Memory (`.citrine/memory/`)
* **Purpose**: Lifetime cognitive storage that persists and version-controls across all sessions.
* **Key Files**:
  * `INDEX.md`: Maps out indexed files.
  * `USER.md`: Stores long-term user preferences, traits, and facts.
  * `general.md`: Stores general system facts, libraries, and common commands.
  * `tools/` and `domains/`: Persistent md-formatted skill folders.
* **Rule**: Do **NOT** write turn logs, temporary outputs, or raw logs here.

### 📁 Transient Workspace (`.citrine/workspace/[session_id]/`)
* **Purpose**: Ephemeral, session-isolated, turn-by-turn data.
* **Key Structure**:
  * `scratchpad.md`: A summary of session events, goals, and facts written automatically on `/exit`.
  * `turns/turn_[timestamp]_[turn_id]/`: Isolated per-turn directories containing:
    * `tool_results/`: Stores large or truncated tool outputs (e.g. command prints).
    * `Artifacts/`: Stores plans, reports, analyses, or generated files.
    * `turn.md`: A markdown summary of the turn.

---

## 3. Mandatory Development Protocols

When implementing features, refactoring, or writing code, you must adhere to the following playbooks under `skills/`:

1. **Test-Driven Development (TDD)**:
   * Location: [test-driven-development/SKILL.md](file:///mnt/860Evo/Projects/Citrine/Citrine-main/skills/software-development/test-driven-development/SKILL.md)
   * Rule: **No production code without a failing test first.** Always write the test, run it to verify failure, implement minimal code to pass, verify success, and refactor.
2. **Writing Implementation Plans**:
   * Location: [writing-plans/SKILL.md](file:///mnt/860Evo/Projects/Citrine/Citrine-main/skills/software-development/writing-plans/SKILL.md)
   * Rule: For multi-step tasks, draft a detailed implementation plan with bite-sized tasks (2-5 minutes of work each) featuring exact paths, copy-pasteable snippets, and exact verification commands.
3. **Plan Mode**:
   * Location: [plan/SKILL.md](file:///mnt/860Evo/Projects/Citrine/Citrine-main/skills/software-development/plan/SKILL.md)
   * Rule: If the user requests a plan, restrict yourself to write-only analysis and save the plan md file under `.citrine/memory/sessions/[session_id]/plans/` without mutating other code or executing scripts.

---

## 4. UI Testing & Validation Procedures

Do **not** edit Python UI files and assume they work without testing. Use the following testing methods:

### 🧪 Automated CLI Testing
Run the Python test suite:
```bash
.venv/bin/pytest
```

### 🖥️ Interactive Web TUI Testing
To test the visual behavior of the Textual interface:
1. Start the local Textual web server in a background task:
   ```bash
   .venv/bin/python scripts/run_tui_web.py
   ```
2. Spawn a **browser subagent** in the IDE targeting:
   `http://127.0.0.1:8000`
3. Command the browser subagent to interact with the interface (clicking input fields, typing commands, checking layout alignment).
4. Terminate the background script once testing is complete.
