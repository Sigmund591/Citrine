# Citrine Web Architecture

This document details the architecture, design conventions, event protocol, and frontend implementation of Citrine's Web Interface subsystem ([`web/`](web/) and [`web/frontend/`](web/frontend/)). It serves as the primary technical reference for maintaining and extending the browser interface.

---

## 1. System Overview & Boundaries

Citrine's web subsystem provides a high-performance, browser-based user interface that functions as an alternative or companion to the Textual terminal UI ([`CitrineOS`](main.py)), offering full feature parity for agentic ReAct workflows.

```mermaid
graph TD
    subgraph Browser ["Web Frontend (React 19 + TypeScript)"]
        UI[React UI Components]
        Red[Session Reducer]
        WS_Client[useSocket Hook]
        Audio[Web Audio API Queue]
        UI -->|user actions| Red
        Red -->|client message| WS_Client
        UI -->|fetch /api/tts/stream| Audio
    end

    subgraph Backend ["FastAPI Server (web/)"]
        EP["FastAPI WebSocket /ws"]
        REST["FastAPI REST Endpoints"]
        WS_Client <-->|JSON Frames| EP
        UI <-->|HTTP / NDJSON| REST
        Session[WebSession]
        Bridge[WebUIBridge]
        EP -->|dispatch message| Session
        Session -->|drives| Bridge
        Bridge -->|asyncio.Queue| EP
    end

    subgraph Core ["Citrine Core (src/)"]
        Agent[ReActAgent]
        Kernel[KernelAdapter]
        Scribe[MemoryScribe]
        Executor[ToolExecutor & CitrineToolBox]
        Session --> Agent
        Session --> Kernel
        Session --> Scribe
        Session --> Executor
        Agent -->|calls AgentUIBridge| Bridge
    end
```

### Clean Layering & Zero Core Modifications

- **Protocol Adherence**: The agent loop communicates exclusively through the [`AgentUIBridge`](src/agents/interfaces.py) protocol. Core agent logic ([`ReActAgent`](src/agents/agent_loop.py), [`StreamHandler`](src/agents/stream_handler.py), [`KernelAdapter`](src/kernel/kernel_adapter.py)) remains 100% untouched and unaware of whether it is driving a terminal or a web browser.
- **Import Boundary**: The [`web/`](web/) package resides at the workspace root, preserving the layered architecture boundaries enforced by `import-linter` for `src/`.
- **Concurrency Model**: While the TUI runs a single session per terminal process, the web backend supports concurrent independent sessions (one per browser tab / connection) via [`WebSession`](web/session.py) instances.
- **Thread Safety**: Unlike Textual where the agent loop runs inside an OS thread (`@work(thread=True)`) requiring `call_from_thread()`, web sessions execute within native asyncio tasks. The [`WebUIBridge`](web/bridge.py) uses a standard non-blocking `asyncio.Queue` (`put_nowait`) to bridge the agent loop and the WebSocket drainer.

---

## 2. Backend Architecture (`web/`)

The backend is organized into three core modules under [`web/`](web/):

### `web/bridge.py` — `WebUIBridge`

Implements the [`AgentUIBridge`](src/agents/interfaces.py) protocol by transforming every semantic UI lifecycle method into a serialized JSON event dictionary pushed into an `asyncio.Queue`:

- **Non-blocking Synchronous Puts**: Calls use `self._queue.put_nowait(...)`, ensuring synchronous callbacks in [`StreamHandler`](src/agents/stream_handler.py) and [`ReActAgent`](src/agents/agent_loop.py) never block the execution loop.
- **Dual Queue Draining**: Exposes `await drain()` (async blocking wait for the WebSocket worker) and `drain_nowait()` (sync non-blocking poll to flush leftover events on task cancellation or disconnect).
- **Status Context Manager**: Provides `status(msg)` context manager capturing `_prev_status` and restoring the prior status state on exit, mirroring the TUI's state stack.
- **Fail-Secure Approval Gate Synchronization**: Manages `_pending_approvals` (dict of `asyncio.Event`) and `_approval_decisions` (dict of decision strings):
  - *Pre-Seeding Defense:* `resolve_approval` rejects decisions targeting unregistered or already-resolved `tool_call_id` keys (`ValueError`), blocking arbitrary pre-seeding or race injection.
  - *Fail-Secure Normalization:* Any invalid, unhandled, or empty decision payload defaults strictly to `"reject"`.
  - *Abort Safety:* `wait_for_approval` blocks on `Event.wait()` within a `try...finally` block that guarantees cleanup of `_pending_approvals` and `_approval_decisions` dictionaries even under `CancelledError` or unexpected disconnections.
  - *Fallback Safety:* If an event unblocks without a recorded decision, `wait_for_approval` returns `"reject"`.
- **Protocol Method Mapping**:
  - `info(msg)`, `warn(msg)`, `error(msg)` $\to$ `{"type": "notice", "text": msg, "level": ...}`
  - `clear_timeline()` $\to$ `{"type": "clear_timeline"}`
  - `toggle_sidebar()` $\to$ `{"type": "toggle_sidebar"}`
  - `update_status(state, tps, ctx_pct)` $\to$ `{"type": "status", ...}`
  - `set_turn(turn_id, skill)` $\to$ `{"type": "set_turn", ...}`
  - `update_tool_budget(used, total)` $\to$ `{"type": "tool_budget", ...}`
  - `prepare_turn(turn_number)` $\to$ `{"type": "turn_start", ...}`
  - `present_turn_response(content, title, next_steps)` $\to$ `{"type": "turn_response", ...}`
  - `print_simple_telemetry(telemetry)` $\to$ `{"type": "telemetry", ...}`
  - `create_streaming_terminal(tool_call_id, tool_name, target)` $\to$ `{"type": "tool_start", ...}`
  - `stream_to_terminal(tool_call_id, text)` $\to$ `{"type": "tool_stdout", ...}`
  - `print_tool_call(tool_name, target, status, tool_call_id)` $\to$ `{"type": "tool_end", ...}`
  - `print_directory_tree(path, content)` $\to$ `{"type": "directory_tree", ...}`
  - `stream_begin(title, kind, style)` $\to$ `{"type": "block_start", ...}`
  - `stream_chunk(chunk)` $\to$ `{"type": "chunk", ...}`
  - `stream_finalize()` $\to$ `{"type": "block_end"}`
  - `end_work_group()` $\to$ `{"type": "work_group_end"}`
  - `request_tool_approval(tool_call_id, tool_name, target, arguments, diff=None)` $\to$ `{"type": "approval_request", "tool_call_id": ..., "name": ..., "target": ..., "arguments": ..., "diff": ...}`
  - `wait_for_approval(tool_call_id)` $\to$ async `Event.wait()` gate; returns `"approve"` or `"reject"`
  - `resolve_approval(tool_call_id, decision)` $\to$ sets `Event`, unblocking `wait_for_approval`

### `web/session.py` — `WebSession` & Helpers

Encapsulates runtime state for an individual browser connection:

- **Isolated Runtime Stack**: Manages per-session instances of [`KernelAdapter`](src/kernel/kernel_adapter.py), [`PromptBuilder`](src/kernel/prompt_builder.py), [`SessionLog`](src/agents/session_log.py), [`MemoryScribe`](src/memory/memory_scribe.py), [`ToolExecutor`](src/tools/tool_executor.py), and [`ReActAgent`](src/agents/agent_loop.py) (with `enable_tts=False`).
- **Capability Management**:
  - `toggle_tool(name, enabled)`: Enables or disables specific tools per session. Enforces strict `final_answer` permanent immunity (cannot be disabled).
  - `toggle_all_tools(enabled)`: Bulk enables/disables tools while preserving `final_answer`.
  - `toggle_skill(name, enabled)`: Toggles skills and invokes `_unlock_skill_tools()` to auto-unlock tools declared in the skill's `allowed-tools` frontmatter without waiting for an agent turn.
  - `toggle_all_skills(enabled, all_skills)`: Bulk toggles skills.
- **Model & Backend Switching**: `set_model(model_name, backend=None)` dynamically resolves the backend from `kernel.backends` if omitted, invokes `kernel.set_backend()`, and updates session kernel configuration, agent model parameters, and stream handler without resetting turn history.
- **Slash Commands**: Server-side command router supporting `/clear` (`/c`, `/cls`), `/agent` (`/a`), `/chat`, `/plan` (`/p`), `/sidebar` (`/sb`), `/consolidate` (`/cons`), and `/help` (`/h`, `/?`).
- **Turn Reconstruction & Deduplication**: `reconstruct_turns_from_events(events)` converts persisted session log events into frontend `Turn` objects (`turnNumber`, `userMessage`, `workGroup`, `response`). Correctly identifies `final_answer` payloads, restores collapsible `ThinkingBlock` reasoning traces with strict per-turn content deduplication (preventing duplicate thinking blocks on reload), and reconstructs gated tool approval decisions, unified diffs, line metrics (`+N -M`), and file badges (`[new !]`, `[New File Created]`, `[Changes Accepted]`) directly from canonical execution records, guaranteeing exact visual fidelity on page reload or session switching without shadow state.
- **Session File Management**:
  - `list_sessions(workspace_root)`: Lists stored sessions with relative timestamps, turn counts, and user goal previews extracted primarily from the initial user message in cumulative `chat_history.json` (falling back to `turn.md` `**User Goal:**` for test fixtures and legacy logs), formatted to a clean single line up to 60 characters with ellipsis. Utilizes an in-memory title cache (`_SESSION_TITLE_CACHE`) to avoid redundant disk I/O and JSON parsing on repeated calls, with automatic cache eviction on `delete_session`.
  - `load_session_history(workspace_root, session_id)`: Reconstructs turns from `chat_history.json`. Guarded against directory traversal via regex and `is_relative_to(sessions_dir)`.
  - `delete_session(workspace_root, session_id)`: Safely removes archived session folders with directory traversal validation.
- **System Telemetry & Metrics**:
  - `get_memory_metrics(workspace_root)`: Computes line counts for `MEMORY.md`, `USER.md`, and document counts in `domain/` and `tools/`.
  - `get_system_info(workspace_root, install_dir)`: Gathers active model, workspace root, murmurs, unlocked tools, and available skills.
  - `get_pulled_models()`: Aggregates models configured across all backends in `.citrine/config.yaml` (`kernel.backends.<backend>.models`) and queries local Ollama `/api/tags` for pulled models. Returns a unified list of models tagged with their respective `backend` (`ollama`, `openrouter`, `gemini`, `openai`, `llamacpp`), parameter size, family, and quantization levels.
- **Graceful Lifecycle**:
  - `abort()`: Cancels the active agent task immediately and emits user warnings.
  - `shutdown()`: Triggers exit-time memory consolidation via `scribe.consolidate()` and shuts down background tool providers (e.g. MCP stdio transports).

### `web/server.py` — FastAPI REST & WebSocket Application

Coordinates HTTP REST endpoints, WebSocket connections, Kokoro TTS pipelines, and static SPA serving:

#### REST Endpoints Inventory

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Serves compiled React SPA `index.html` from `web/frontend/dist/`. |
| `GET` | `/api/sessions` | Lists all stored sessions with metadata, relative timestamps, and turn counts. |
| `GET` | `/api/sessions/{session_id}/history` | Retrieves reconstructed turn history for an archived session (traversal protected). |
| `POST` | `/api/sessions` | Generates a fresh session ID timestamp (`YYYYMMDD_HHMMSS`). |
| `DELETE` | `/api/sessions/{session_id}` | Deletes session directory and checkpoints from disk. |
| `POST` | `/api/sessions/{session_id}/rollback` | Rolls back workspace files and truncates turn history to specified target turn (`{"turn_number": int}`). |
| `GET` | `/api/commands` | Returns slash command registry with descriptions and aliases. |
| `GET` | `/api/system/info` | Returns system identity, workspace name, murmurs, tools, skills, and memory metrics. |
| `GET` | `/api/system/state` | Returns live memory state (`index_lines`, `user_lines`, `docs_count`). |
| `GET` | `/api/models` | Lists models across configured backends and local Ollama, the active model, and `active_backend`. |
| `POST` | `/api/models/select` | Updates active model and backend (`{"model": str, "backend": str \| None}`) across active sessions and runtime configuration. |
| `GET` | `/api/system/capabilities` | Returns unlocked tools, available skills, and disabled tool/skill lists. |
| `POST` | `/api/system/capabilities/toggle` | Toggles an individual tool or skill on/off. |
| `POST` | `/api/system/capabilities/toggle-all` | Bulk enables or disables all tools or skills. |
| `POST` | `/api/tts` | Monolithic WAV speech synthesis backed by in-memory SHA-256 LRU cache. |
| `POST` | `/api/tts/stream` | Low-latency streaming speech synthesis. Streams NDJSON lines (`{"idx": int, "text": str, "audio": "<base64_wav>"}`) chunked sentence-by-sentence via Kokoro. Chunk 0 arrives within ~350–400ms. Aborts worker thread on client disconnect; concatenates and caches complete audio on completion. |

#### REST & WebSocket Security Boundary

The web gateway enforces strict origin validation and cross-site attack prevention across both HTTP REST endpoints and the WebSocket connection via `is_allowed_origin()`:

1. **Cross-Origin & CSRF Defense (`validate_origin_middleware`)**:
   - Inspects the `Origin` header of every incoming HTTP request.
   - Validates the origin hostname against authorized local hosts (`localhost`, `127.0.0.1`, `::1`, `testserver`) and explicitly configured `citrine_config.web.allowed_origins`.
   - Rejects unauthorized cross-origin requests immediately with `403 Forbidden` (`{"detail": "Forbidden: Cross-origin request rejected."}`).
   - Rejects `Origin: "null"` to block execution from sandboxed iframes or local `file:///` contexts.
   - For mutating HTTP requests (`POST`, `PUT`, `DELETE`, `PATCH`), validates the `Referer` header if `Origin` is omitted, eliminating Cross-Site Request Forgery (CSRF) vectors against session deletion, rollback, and capability toggling endpoints.

2. **WebSocket Handshake & CSWSH Defense**:
   - Re-validates the client `Origin` header using `is_allowed_origin()`.
   - Rejects unauthorized cross-origin connections immediately with close code 1008 (Policy Violation) to eliminate Cross-Site WebSocket Hijacking (CSWSH).

#### WebSocket Route (`/ws`)

Accepts connections with optional `?session_id=` query parameter:

1. **Handshake & Session Initialization**: Re-validates origin via `is_allowed_origin()`, rejecting unauthorized connections with close code 1008. Accepts authorized sockets, initializes a [`WebSession`](web/session.py), and emits a `session_init` payload containing the session ID, active model, active backend, command list, memory metrics, tools, skills, and disabled capability lists.
2. **Concurrent Workers**:
   - `_drainer`: Background task that continuously awaits `session.bridge.drain()` and forwards JSON frames to the browser. Flushes remaining events via `drain_nowait()` on cancellation.
   - `_reader`: Message loop listening for incoming client frames (`user_message`, `command`, `abort`, `rollback_turn`, `select_model`, `toggle_tool`, `toggle_all_tools`, `toggle_skill`, `toggle_all_skills`, `approval_response`).
3. **Turn Execution**: Spawns `session.submit_message(content)` as a fire-and-forget `asyncio.Task`, keeping the WebSocket reader active for concurrent mid-turn messages (e.g. `approval_response`, `abort`). Duplicate submissions while a turn is active are rejected. The `finally` block in `submit_message` guarantees emission of `turn_complete` and resets status to `Idle`.
4. **Teardown**: On client disconnect or error, removes session from active registry, cancels drainer, and runs `session.shutdown()`.

---

## 3. WebSocket Event Protocol

All communication over `/ws` is formatted as UTF-8 JSON frames.

### Server $\to$ Client Events

| Event `type` | Payload Fields | Description |
| --- | --- | --- |
| `session_init` | `session_id`, `model`, `backend`, `commands`, `memory`, `tools`, `skills`, `disabled_tools`, `disabled_skills` | Emitted immediately after WebSocket connection handshake. |
| `model_changed` | `model`, `backend` | Confirms active model and backend switch. |
| `capabilities_updated` | `disabled_tools`, `disabled_skills` | Broadcasts updated tool/skill disabled states. |
| `turn_start` | `turn_number` | Signals start of an execution turn. |
| `block_start` | `title`, `kind`, `style` | Initiates an intermediate content block (`thinking` or `agent`). |
| `chunk` | `text` | Streams incremental text chunks into active block. |
| `block_end` | — | Finalizes current thinking or agent block. |
| `tool_start` | `tool_call_id`, `name`, `target` | Opens a new tool execution panel with running status. |
| `tool_stdout` | `tool_call_id`, `text` | Streams real-time stdout to an active tool panel. |
| `tool_end` | `tool_call_id`, `name`, `target`, `status` | Concludes tool execution with `success` or `error`. |
| `turn_response` | `content`, `title`, `next_steps` | Emits final synthesized response and next-step actions. |
| `turn_complete` | — | Concludes the full turn cycle and clears busy state. |
| `work_group_end` | — | Collapses the work group container for the turn. |
| `notice` | `text`, `level` (`info`\|`warning`\|`error`) | Inline system notification banner. |
| `status` | `state`, `tps`, `ctx_pct` | Real-time agent state, throughput, and context budget percentage. |
| `tool_budget` | `used`, `total` | Current tool execution count against configured limit. |
| `set_turn` | `turn_id`, `skill` | Updates active turn ID and skill tag in status bar. |
| `telemetry` | `telemetry` | Execution metrics, turn tokens, and duration breakdown. |
| `directory_tree` | `path`, `content` | Renders a formatted directory tree block. |
| `clear_timeline` | — | Directs frontend to wipe cognitive timeline. |
| `turn_rollback` | `target_turn`, `turns`, `reverted_files` | Directs frontend to truncate timeline to target turn and reflects reverted workspace files. |
| `toggle_sidebar` | — | Directs frontend to toggle session sidebar visibility. |
| `error` | `text` | System or protocol error message. |
| `approval_request` | `tool_call_id`, `name`, `target`, `arguments`, `diff` (optional) | Suspends turn execution and requests user confirmation with diff preview for gated tools. |

### Client $\to$ Server Messages

| Message `type` | Payload Fields | Description |
| --- | --- | --- |
| `user_message` | `content` | Submits a prompt for agent execution. |
| `rollback_turn` | `turn_number` | Requests workspace rollback and timeline truncation to the specified turn. |
| `command` | `command` | Dispatches a slash command (e.g. `/clear`, `/agent`, `/plan`). |
| `abort` | — | Requests immediate cancellation of the active turn. |
| `select_model` | `model`, `backend` (optional) | Requests active model and backend switch. |
| `toggle_tool` | `name`, `enabled` | Enables or disables an individual tool. |
| `toggle_all_tools` | `enabled` | Bulk enables or disables all tools. |
| `toggle_skill` | `name`, `enabled` | Enables or disables an individual skill. |
| `toggle_all_skills` | `enabled`, `skills` | Bulk enables or disables all skills. |
| `approval_response` | `tool_call_id`, `decision` (`approve`\|`reject`) | Resolves a pending approval gate, resuming or skipping tool execution. |

---

## 4. Frontend Architecture (`web/frontend/`)

The web frontend is a single-page application built with **React 19**, **TypeScript**, and **Tailwind CSS v3**.

```text
web/frontend/src/
├── main.tsx                  # React application mount point (zero-FOUC theme hydration)
├── App.tsx                   # Three-pane layout, shortcut handlers, & WebSocket orchestration
├── types.ts                  # Protocol event schemas & UI state definitions
├── themes.ts                 # Multi-theme metadata, palette definitions, & DOM theme helpers
├── reducer.ts                # Pure session state machine (sessionReducer)
├── index.css                 # Dynamic CSS variables, scrollbars, markdown styles
├── vite-env.d.ts             # Vite client types
├── hooks/
│   ├── useSocket.ts          # WebSocket connection lifecycle, message dispatch, reconnect loop
│   └── useAutoScroll.ts      # Pinned scrolling with user-scroll-up proximity detection
└── components/
    ├── SessionSidebar.tsx    # Left sidebar: session navigation, search, new session, delete
    ├── ChatTimeline.tsx      # Central scrollable timeline of turns
    ├── AgentStatePanel.tsx   # Right drawer: memory stats, murmurs, tool history, capabilities
    ├── DashboardBanner.tsx   # ASCII banner and workspace stats
    ├── CommandPalette.tsx    # Quick command dialog (Ctrl+P / Ctrl+K) with theme switching
    ├── ThemeSelector.tsx     # Palette popover (🎨) with Alchemical & Developer swatches
    ├── SlashHints.tsx        # Floating slash autocomplete menu triggered by "/" in PromptBar
    ├── StatusBar.tsx         # Real-time state, model, TPS, context %, tool budget
    ├── PromptBar.tsx         # Auto-resizing textarea with Send/Stop toggle and history navigation
    ├── WorkGroup.tsx         # Collapsible container for turn reasoning and tool executions
    ├── ThinkingBlock.tsx     # Collapsible reasoning block (auto-collapses on finalize)
    ├── StreamingAgentBlock.tsx # Live streaming thought/plan block
    ├── ToolTerminal.tsx      # Unified tool card: dynamic status cues (⚡/⚙/✓/✗), diff metrics (+N -M), drawer tabs (Diff & Output)
    ├── AgentMessage.tsx      # Framed agent response card, external action toolbar (TTS/Copy), and next-step pills
    ├── UserMessage.tsx       # Right-aligned user chat bubble with turn-back arrow (↺), copy prompt button, and inline "Rewind & Edit" rollback confirmation card
    ├── SystemNotice.tsx      # Styled alerts for info, warning, and error notices
    ├── ApprovalGate.tsx      # Modular HITL diff/command components: DiffViewer, CodeDiffApprovalCard, CommandApprovalCard
    └── ModelSelector.tsx     # Dual Provider Selector dropdown + provider-scoped Model Selector dropdown
```

### State Machine (`reducer.ts`)

State management is centralized in `sessionReducer`:

- **Immutability & Turn Scoping**: Events are mapped into the active turn or append new turns when `turn_start` fires.
- **Backend & Model Tracking**: Tracks the active `backend` in `SessionState` across `session_init`, `model_changed`, `CONNECTED`, and `SET_MODEL`.
- **WorkGroup Lifecycle**: Intermediate blocks (`thinking`, `agent`, `tool`, `notice`, `directory_tree`) accumulate within `turn.workGroup.blocks`. Human-in-the-Loop approvals are unified directly into `ToolBlock` (`approval?: ToolApprovalInfo`), eliminating separate stacked approval blocks and duplicate banners. When an `approval_request` arrives, the tool card renders in pending mode with interactive Approve/Reject buttons (and syntax-highlighted diffs for file edits), forcing the work group open with a pulsing "⚡ Approval Needed" header. The `RESOLVE_APPROVAL` action transitions the decision in-place. On completion, the tool collapses to a single-row status stub with color-coded cues (`✓` Success/Approved in green, `✗` Rejected/Error in red, `⚙` Running in primary), diff metrics (`+N -M`), file badges (`[new !]`, `[Changes Accepted]`, `[New File Created]`), and expandable drawer tabs (Diff & Output). Defensive deduplication in both `reconstruct_turns_from_events` and `WorkGroup.tsx` guarantees identical reasoning traces are never duplicated across page reloads. When `turn_response` arrives, the work group is finalized and auto-collapsed.
- **Capability Synchronization**: Actions like `SET_CAPABILITIES`, `TOGGLE_TOOL`, and `TOGGLE_SKILL` keep client toggle states aligned with backend registries.
- **Turn Rollback**: The `ROLLBACK_TURN` action (from either the `↺` rewind button or the `rollback_turn` WebSocket event from the server) prunes all turns $\ge$ `targetTurn` from state and resets `agentBusy: false`. The `handleRewind` callback in `App.tsx` simultaneously sends `rollback_turn` over the WebSocket and populates `PromptBar` with the previous prompt content for immediate editing.

### Dual Provider & Model Selectors (`ModelSelector.tsx` & `StatusBar.tsx`)

The model selection interface positioned in the status bar uses an integrated companion dual-dropdown pattern:

- **Provider Selector**: Upward-opening popover displaying all configured providers (`⚡ OpenRouter`, `✦ Gemini`, `◈ OpenAI`, `◆ Local (Ollama)`, `▲ llama.cpp`) along with model count badges. Selecting a provider switches the active backend, updates runtime configuration, and automatically selects the first model for that provider if the currently selected model belongs to a different backend.
- **Provider-Scoped Model Selector**: Upward-opening popover displaying **strictly the models belonging to the currently selected provider**. Models are grouped and filtered by backend, preventing cluttered menus and eliminating cross-provider selection errors.
- **Conversation State Continuity**: Switching backends and models mid-conversation does not reset the turn history or cognitive timeline. Full session context and tools remain active across switches.
- **Environment & Key Bootstrap**: The web server automatically loads `.env` on boot via `load_dotenv()`, ensuring credentials (`OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`) are available for direct provider calls. Alternatively, API keys can be specified directly in `config.yaml` under `kernel.backends.<backend>.api_key`.

### Session Lifecycle, Accumulation & Clean Socket Transitions

The web client mirrors modern AI chat interfaces (such as Gemini and ChatGPT) where conversation sessions accumulate smoothly as turns are processed:

- **Clean WebSocket Teardown (`useSocket.ts`)**: When switching sessions or creating a new chat, `closeCurrentSocket()` proactively strips all event handlers (`onopen`, `onmessage`, `onerror`, `onclose`) from the retiring socket before calling `ws.close()`. This eliminates race conditions where an old socket's delayed asynchronous close event inadvertently dispatches `DISCONNECTED`, zeroes out `wsRef.current`, or triggers phantom reconnect loops on active sessions.
- **Instance-Guarded Callbacks**: All WebSocket callbacks check `if (wsRef.current !== ws) return` to ensure stale closures from discarded connections can never mutate active state.
- **Accurate Topic Extraction & Title Caching (`session.py`)**: `list_sessions()` derives session titles from the first `"kind": "user"` event in `chat_history.json`. Multi-turn conversations permanently retain their opening question as the sidebar title rather than having it replaced by intermediate tool goals. An in-memory cache (`_SESSION_TITLE_CACHE`) stores parsed titles to eliminate disk I/O storms during frequent sidebar polling, with automatic invalidation upon session deletion. Fallback to `turn.md` `**User Goal:**` is maintained for legacy sessions and test fixtures.
- **Event-Driven & Polling Auto-Refresh (`SessionSidebar.tsx` & `App.tsx`)**: The sidebar listens to a `refreshTrigger` signal incremented whenever an agent turn concludes (`state.agentBusy` transitions from `true` to `false`) or a new session is created. A 20-second polling interval while the sidebar is open provides secondary synchronization.
- **Home & New Chat Routing**: Clicking "Citrine" (home) or "+ New Chat" generates a fresh session ID and mounts a clean timeline. Empty sessions do not clutter the disk until the user sends their first prompt, at which point the session is committed to `.citrine/sessions/<session_id>/turns/` and instantly appears in the sidebar.

### Message Bubble & Card Architecture (`UserMessage.tsx` & `AgentMessage.tsx`)

Conversational turns use complementary framed bubbles with width caps to maintain readability across arbitrary window sizes:

- **`UserMessage`**: Right-aligned (`flex justify-end`) bubble capped at `max-w-[80%]` with `bg-surface-hover border border-rule-subtle rounded-2xl rounded-br-md`.
- **`AgentMessage`**: Left-aligned (`flex flex-col items-start`) card bubble capped at `max-w-[85%] sm:max-w-[80%]` (dynamically expanding to `max-w-[96%] sm:max-w-[92%]` when markdown tables are present) with `bg-surface border border-rule-subtle rounded-2xl rounded-bl-md shadow-sm`.
  - **Code Fences**: Styled with `bg-bg/90 border border-rule-subtle` for sunken editor contrast against the `bg-surface` card.
  - **Markdown Tables**: Wrapped in an `overflow-x-auto` container with `bg-bg/40 border border-rule shadow-inner rounded-lg` so wide multi-column tables stay completely contained inside the bubble without clipping or edge bleeding. Styled with high-contrast `bg-surface-bright/70` headers, subtle row borders, hover highlights, and compact code badges (`text-xs bg-bg/80 border border-rule-subtle/50`).
  - **External Toolbars**: The action toolbar (`Read aloud`, `Copy`) and interactive `next_steps` buttons sit directly outside beneath the card bubble (`mt-1.5 px-1`), keeping message content clean and uncluttered.

### Streaming Web Audio TTS Pipeline (`AgentMessage.tsx`)

When the user clicks the "Read" audio button on an agent response:

1. **Single-Speaker Playback Coordinator (`stopAllTTS`)**:
   - To prevent overlapping audio ("double-speak") when clicking "Read" on a new response while a previous response is still reading aloud, the UI invokes [`stopAllTTS()`](../web/frontend/src/components/AgentMessage.tsx).
   - Any previous message's in-flight HTTP fetch is aborted via `abortController.abort()`, scheduled `AudioBufferSourceNode`s are immediately stopped, and its button state reverts to `"Read"` (`idle`).
   - `stopAllTTS()` is also invoked on new prompt submissions (`handleSubmit`), user abort requests (`handleAbort`), and session switching in [`App.tsx`](../web/frontend/src/App.tsx).
2. **AudioContext Initialization**: Resumes or initializes browser `AudioContext` on user gesture.
3. **NDJSON Chunk Fetch**: Initiates a `POST` request to `/api/tts/stream` with `{ "text": content }` using an `AbortController`.
4. **Queue Scheduling**:
   - As NDJSON lines (`{"idx": int, "text": str, "audio": "<base64_wav>"}`) stream in, each base64 chunk is converted to an `ArrayBuffer` and decoded via `audioCtx.decodeAudioData()`.
   - Chunks are scheduled seamlessly along a timeline: `startTime = Math.max(audioCtx.currentTime, nextStartTime); nextStartTime = startTime + audioBuffer.duration`.
   - Playback starts immediately on chunk 0 (~350–400ms latency) while subsequent sentences synthesize in the background.
5. **Interruption & Teardown**: Clicking "Stop" or aborting stops active `AudioBufferSourceNode` instances, cancels the HTTP fetch, and resets timeline refs. Reader loops and async decode handlers check `controller.signal.aborted` to discard stale buffers and prevent post-abort state leaks.
6. **Fallback**: If server TTS is disabled (HTTP 503) or fails, the component automatically falls back to browser speech synthesis (`window.speechSynthesis`).

### Multi-Theme Architecture & Design System

Citrine features an alchemical, multi-palette styling engine supporting **11 total themes** organized into two distinct collections. Unlike superficial filter overlays, each theme redefines the fundamental canvas, panel elevations, borders, syntax highlights, and accent hierarchies:

#### The Alchemical Magnum Opus Collection

Rooted in Citrine's alchemical namesake and the stages of the *Magnum Opus*:

1. **Rubedo** (*The Red Work / Ultimate Wholeness*): Deep garnet wine velvet canvas (`#18080d` / `#240c14`), ruby crimson primary (`#ff385c`), warm gold accent (`#f5a623`), and ethereal violet thinking traces.
2. **Albedo** (*The White Work / Purification*): Luminous high-clarity light theme with a pearl/alabaster canvas (`#f0f2f7` / `#ffffff`), hermetic sapphire primary (`#2563eb`), jade green accent (`#059669`), and slate typography.
3. **Nigredo** (*The Black Work / Prime Matter*): Abyssal OLED void black canvas (`#060608` / `#0f0f14`), electric violet primary (`#9d72ff`), cyan accent (`#38bdf8`), and crisp bone white typography (`#dedee8`).
4. **Emerald Tablet** (*Hermetic Wisdom*): Deep mystical malachite green canvas (`#06180e` / `#0c2617`), radiant neon emerald primary (`#00f59b`), and warm gold accent (`#fbbf24`).

#### The Developer Classics Collection

Industry-standard dark palettes curated for zero-fatigue development:
5. **Tokyo Night** *(Default)*: Neon-noir deep twilight canvas (`#13111c` / `#1a1626`) & vibrant amber/cyan accents.
6. **Catppuccin Mocha**: Cozy, soothing dark pastel palette on warm mocha slate (`#1e1e2e` / `#252538`) with soft mauve primary (`#cba6f7`).
7. **Nord**: Arctic cool, minimalist Polar Night slate canvas (`#242933` / `#2e3440`) and frost cyan/ice blue accents (`#88c0d0`).
8. **Dracula**: High-contrast vampiric dark purple-slate (`#1e1f29` / `#282a36`) with neon pink primary (`#ff79c6`) and purple accent (`#bd93f9`).
9. **Gruvbox Dark**: Warm retro earth tones and sepia-charcoal canvas (`#1d2021` / `#282828`) with bright orange primary (`#fe8019`) and bamboo parchment text (`#ebdbb2`).
10. **Rosé Pine**: Soho chic, muted dark pine canvas (`#191724` / `#1f1d2e`), rose gold primary (`#ebbcba`), and iris lavender accent (`#c4a7e7`).
11. **One Dark Pro**: The iconic balanced slate editor theme (`#21252b` / `#282c34`) with cyan primary (`#61afef`) and purple accent (`#c678dd`).

#### Technical Implementation

- **Dynamic CSS Variables & Opacity Modifiers**: `web/frontend/src/index.css` defines root CSS variables using space-separated RGB channel numbers (`--c-bg: 24 8 13;`). Tailwind tokens in `tailwind.config.js` map to `rgb(var(--c-token) / <alpha-value>)`, enabling full Tailwind alpha-modifier support across all components (`bg-surface/90`, `bg-accent/20`, etc.).
- **Zero-FOUC Hydration**: In `main.tsx`, the stored theme is read synchronously from `localStorage.getItem("citrine-theme")` and immediately assigned to `document.documentElement.setAttribute("data-theme", theme)` before the React tree mounts, eliminating visual flash of unstyled content.
- **Theme Selection UI**:
  - **`ThemeSelector.tsx`**: Accessible popover button in the top navigation bar (`🎨`) with grouped category sections, active indicators, keyboard accessibility, and 3-swatch color previews (canvas, primary, accent).
  - **`CommandPalette.tsx`**: Direct theme switching commands via `Ctrl+K` or `Ctrl+P` (e.g., `theme:rubedo`, `theme:emerald-tablet`).
- **Syntax Highlighting & Terminal Adaptability**: Code blocks and terminal stdout windows inherit active theme tokens, ensuring high-contrast readability across all 11 dark and light palettes.

- **Backgrounds**: `bg`, `surface`, `surface-hover`, `surface-bright`
- **Accents**: `primary`, `primary-dim`, `primary-bright`, `accent`, `accent-dim`, `accent-bright`, `thinking`
- **States**: `success`, `success-dim`, `warning`, `warning-dim`, `danger`, `danger-dim`
- **Dividers & Text**: `rule`, `rule-subtle`, `text`, `text-bright`, `dim`
- **Typography**: Inter for UI labels; JetBrains Mono for code blocks, terminals, and status indicators.

---

## 5. Operations & Development Workflows

### Running Standalone (Production Mode)

The FastAPI server hosts the compiled static bundle directly:

```bash
# 1. Build frontend production assets
cd web/frontend
npm install
npm run build
cd ../..

# 2. Start the web server from workspace root
PYTHONPATH=. .venv/bin/python -m web
```

The interface is served at **`http://127.0.0.1:8000`**.

### Development Mode (Vite Hot-Reload)

For rapid frontend development with instant HMR:

```bash
# Terminal 1: Start backend (from workspace root)
PYTHONPATH=. .venv/bin/python -m web

# Terminal 2: Start Vite dev server
cd web/frontend
npm run dev
```

Open **`http://localhost:5173`**. Vite automatically proxies WebSocket traffic (`/ws`) and REST endpoints (`/api`) to `http://127.0.0.1:8000`.

### Testing

Unit tests for the web bridge protocol, REST endpoints, capabilities, and TTS stream reside in `tests/web/`:

```bash
PYTHONPATH=. .venv/bin/python -m pytest tests/web/ -v
```

All tests mock network sockets and LiteLLM completions, verifying protocol integrity without external services.
