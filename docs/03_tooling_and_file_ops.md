# Tooling Engine & File Operations

Citrine relies on a Pydantic-validated tool registry that executes local OS commands with strict, deterministic logic.

## Semantic Code Intelligence (AST Mapping)

To preserve the context window, the agent avoids brute-force file reads. It utilizes `ASTManager` (`code_intelligence.py`) to parse Python Abstract Syntax Trees (AST).

- `get_project_outline`: Maps all classes and functions across the workspace.
- `read_symbol`: Extracts the exact lines of a specific function or class definition, avoiding line-number hallucinations.

## Deterministic File Editing

File modifications are strictly literal. The system does not employ fuzzy whitespace matching or line-anchor guessing.

- For surgical string replacements, the agent uses `patch_file`, which requires an exact string match.
- If an exact match cannot be made due to indentation or formatting, the agent is instructed to use `read_symbol` to verify the exact bytes before patching.

## System Operations

The agent has direct, unhindered access to the underlying OS.

- `run_bash_command`: Executes standard shell commands with a 30-second timeout.
- `run_python_snippet`: Executes arbitrary Python code. (The theatrical sandbox has been removed to allow legitimate file I/O during data processing tasks).
- `fetch_url`: Pulls documentation and StackOverflow solutions cleanly using standard `urllib` and `trafilatura` extraction.
