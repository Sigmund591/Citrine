# Citrine: Core Architecture & MCP Decoupling

Citrine is a lean, async-first, local-first autonomous agent environment. The system decouples the communication/orchestration layer from the tooling execution environment to ensure event loop safety, memory efficiency, and deterministic control.

## 1. Decoupled MCP Client-Server Architecture

Rather than executing tools directly within the main process or importing them dynamically into the TUI's event loop, Citrine v0.1.0 uses a strict **Client-Server Model** based on the Model Context Protocol (MCP):

* **The MCP Client (`main.py` & `src/tools/mcp_client.py`):** Runs inside the main thread's async event loop. It acts as the coordinator, managing the Textual TUI, orchestrating turns, running LiteLLM completions, and displaying output.
* **The MCP Server (`src/tools/mcp_server.py`):** Spawns as a standalone OS subprocess running in an isolated execution sandbox. The server registers and runs all filesystem, system, and web tools using a Pydantic-validated registry.
* **Communication:** The Client and Server communicate asynchronously via standard input/output (`StdioServerParameters`) using JSON-RPC.

### Why Decoupling Matters (Avoiding Async Contamination)

In single-process async architectures, executing a blocking synchronous command (such as `requests.get()`, `subprocess.run()`, or complex filesystem operations) inside an async function will silently freeze the entire Python event loop. In a TUI-based application like Citrine, this causes the user interface to hang, stops background rendering, and prevents real-time logging.

By running the tools inside a dedicated subprocess:

1. All blocking operations (e.g., shell command timeouts, heavy file reads) happen in the subprocess.
2. The main TUI process simply awaits the JSON-RPC response non-blockingly using standard `asyncio` constructs.
3. The event loop remains completely responsive, allowing smooth animations, real-time status updates, and interactive user inputs.

---

## 2. The ReAct Orchestration Loop

The agent runs on a structured, event-driven ReAct loop in `src/agents/agent_loop.py`:

```mermaid
sequenceDiagram
    participant User
    participant TUI as "Citrine Client (TUI)"
    participant LLM as "Model Backend"
    participant MCP as "MCP Server Subprocess"

    User->>TUI: Submits Query / Goal
    Note over TUI: Auto-injects Semantic Memory
    TUI->>LLM: Send Master Context (FILE_TREE.md + MEMORY.md + AGENTS.md) + Chat History
    loop ReAct Loop (Up to 15 tools/turn)
        LLM->>TUI: Emit Assistant Response (Thinking + Tool Call)
        TUI->>TUI: Render Thought Stream to UI
        TUI->>MCP: Asynchronously Dispatch Tool Call (JSON-RPC)
        MCP->>MCP: Validate schema via Pydantic & Execute
        MCP-->>TUI: Return Tool Result / Observation
        TUI->>LLM: Feed Observation back to Context
    end
    LLM->>TUI: Final Answer
    TUI-->>User: Render Final Response
```

1. **Think:** The model processes step-by-step logic in its native reasoning channel.
2. **Act:** The model issues one or more tool calls as structured JSON.
3. **Observe:** The client validates the tool names, forwards them asynchronously to the MCP server subprocess, retrieves the stdout observation, and feeds it back into the model's history.

---

## 3. Real-Time Streaming and Output Routing

Citrine separates model reasoning from conversational speech without relying on fragile regex filters or post-generation parsing hacks:

* **Reasoning Stream:** When the backend model emits thinking chunks (e.g., `<think>` tokens), the `KernelAdapter` interceptor yields a `("thinking", chunk)` tuple. The UI displays these in a styled "Thinking" block in real time.
* **Speech Stream:** When the model outputs standard text, the adapter yields an `("agent", chunk)` tuple. This is streamed directly to the timeline and sent to the Kokoro text-to-speech engine.

This clean structural routing eliminates context-poisoning artifacts and ensures compatibility with diverse models (Ollama, DeepSeek, Claude, Gemini) out of the box.
