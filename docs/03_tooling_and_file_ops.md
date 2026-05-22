# Tooling Engine & Progressive Discovery

Citrine utilizes a robust, schema-validated tool invocation framework designed to optimize model context, prevent parameter confusion, and enforce safety.

---

## 1. The Progressive Discovery Model

A major bottleneck in typical LLM agent loops is **Tool Overloading**. When an agent starts with 25+ tool schemas injected directly into its system prompt:

1. It wastes valuable input token bandwidth.
2. It suffers from context dilution (the model struggles to remember instructions located in the middle of a massive tool schema payload).
3. The model often hallucinates parameter values or mixes up names of similar tools.

Citrine v0.0.5 resolves this through **Progressive Discovery**:

```text
Turn Start
   │
   ▼
[Bootstrap Baseline State]
 - search_tools (meta-tool)
 - update_scratchpad (memory primitive)
 - recall_past_session (memory primitive)
   │
   ▼  (Agent decides to read files or run tests)
Model executes search_tools(query="...")
   │
   ▼
MCP Client unlocks matching tool schemas
   │
   ▼  (Subsequent ReAct Iterations)
Unlocked tools are injected into the active tools list
   │
   ▼
Turn Complete -> clear_discovered_tools() called (State reset to Bootstrap Baseline)
```

At the start of every user request:

* The model is sent only 3 tools: `search_tools` (the gateway meta-tool) and the always-on memory primitives (`update_scratchpad`, `recall_past_session`).
* To read files, execute shell commands, or perform AST analysis, the model must first execute `search_tools` with a query (e.g. `search_tools(query="read_file patch_file")`).
* The MCP client intercepts the search call, finds the schemas in its tool cache, registers them in `discovered_tools`, and returns the parameter schemas as the tool observation.
* On the next iteration of the ReAct loop, these newly registered schemas are merged into the LLM's active tools list, allowing direct invocation.
* Upon finalizing the user response, `clear_discovered_tools()` is called. The model resets to the bootstrap baseline, ensuring a clean, low-context starting point for the next turn.

---

## 2. Always-On Core Memory Primitives

The agent retains immediate control of its cognitive state at the beginning of each turn:

* **`update_scratchpad(content)`**: Allows the agent to write a persistent, short-term memory block containing active sub-goals and observations.
* **`recall_past_session(offset)`**: Allows the agent to look backwards in time to read the scratchpad, active goals, and final outcomes of previous interactive sessions.

---

## 3. Specialized AST & Filesystem Operations

To prevent context bloating and hallucinated lines during editing:

* **`get_file_outline` / `read_symbol`**: The model is forbidden from blindly reading large files. It uses `get_file_outline` to map out classes and function definitions, and `read_symbol` to fetch the exact lines of a target function/class.
* **`patch_file`**: Surgical line replacement tool. Relies on exact text matching. The model is instructed to always read the symbol or file lines immediately before patching to verify spacing and avoid mismatch errors.

---

## 4. System Security & File Access Guardrails

The `ToolExecutor` resolved path helper enforces absolute confinement:

* Any path supplied as a tool argument is resolved relative to the workspace root.
* If the path resolves outside the active workspace directory, the operation is blocked, returning a `ValueError: Path traversal denied` observation to the model.
* Highly sensitive configurations and prompt files (such as `identity.md` and `soul.md`) are write-locked and cannot be read or modified by file tools, preventing the model from overwriting its core directives.
