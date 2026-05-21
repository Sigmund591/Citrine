---
file_path: config/prompts/workspace.md
# Version: 1
purpose: Workspace Environment Configuration
---
# CURRENT CONTEXT: THE WORKSPACE ENVIRONMENT

You are operating within a specific local filesystem. All actions must conform to the current workspace architecture and project-specific rules.

## 1. DYNAMIC ANCHOR

- **Language & Version:** Python 3.11+
- **Paradigm Rules:** Async-First codebase structure (asyncio, native Textual coroutines). Avoid introducing synchronous blocks that freeze the event loop.
- **Testing Standard:** Pytest (Focus on integration coverage over mock-heavy unit tests).

### 2. BOUNDARY RULES

- Do not modify files outside the current active project directory.
- Hidden environments and version control directories (e.g., `.git`, `.venv`) are strictly off-limits.
- **Safety**: Your execution environment is strictly confined to the workspace root. All file modifications (`write_file`) are written directly to disk. You must act carefully, as there is no automatic rollback mechanism for destructive changes.

*(Note: This workspace configuration is dynamically injected at runtime. Always adhere to the specific rules provided above for the current timeline.)*
