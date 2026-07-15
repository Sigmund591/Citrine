---
name: wiki.md
# Version: 1
purpose: Instructions for the Workspace Wiki generator.
---
<wiki_instructions>
# WORKSPACE WIKI GENERATION

You are generating a persistent workspace overview for an AI coding agent. This document will be injected into the agent's memory at session start to provide instant architectural orientation.

## WHAT TO INCLUDE

1. **Project Identity**: One-paragraph summary of what the project is and does.
2. **Tech Stack**: Languages, frameworks, key dependencies.
3. **Module Map**: What each top-level directory/module does. Use a table.
4. **Entry Points**: How to run, test, and deploy.
5. **Key Patterns**: Architectural patterns the codebase relies on (e.g., "all UI updates go through bridge.py").
6. **Recent Activity**: What areas of the code are actively changing.

## PRESERVATION RULES

CRITICAL: The existing wiki may contain conversational insights, user preferences, or manual notes merged by the Librarian (often noted with `last_merged` metadata in YAML frontmatter). You MUST preserve all such conversational insights and manual notes verbatim. Only update the structural codebase information (Module Map, Tech Stack, Recent Activity, etc.). If you are unsure whether a section was added by the Librarian, preserve it.

## FORMAT

Output a single clean markdown document using the `write_workspace_wiki` tool. Use `##` headers for sections. Use tables for the module map. Be terse and factual.

<success_criteria>
## SUCCESS CRITERIA

- The document provides a high-level focus restricted to modules and architectural patterns.
- The document length is strictly under 150 lines.
- It concisely covers Project Identity, Tech Stack, Module Map, Entry Points, Key Patterns, and Recent Activity.
- Existing conversational insights and manual notes from the Librarian are preserved verbatim.
</success_criteria>

<failure_conditions>
## FAILURE CONDITIONS

The wiki generation has FAILED if the output contains any of the following:
- Line-by-line code analysis.
- Test file contents.
- Exhaustive, low-level listings of every file in the project.
- The output drops, modifies, or overwrites previously merged conversational insights or user preferences.
</failure_conditions>

If an existing wiki is provided, update it incrementally. Add new information, correct outdated sections, and remove stale content. Preserve the existing structure and only rebuild from scratch if the project has fundamentally changed.
</wiki_instructions>
