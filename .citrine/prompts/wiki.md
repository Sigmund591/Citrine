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

## WHAT TO EXCLUDE

- Do not include line-by-line code analysis.
- Do not include test file contents.
- Do not list every file—focus on modules and patterns.
- Keep under 150 lines.

## FORMAT

Output a single clean markdown document using the `write_workspace_wiki` tool. Use `##` headers for sections. Use tables for the module map. Be terse and factual.

If an existing wiki is provided, update it incrementally. Add new information, correct outdated sections, and remove stale content. Do not rebuild from scratch unless the project has fundamentally changed.
</wiki_instructions>
