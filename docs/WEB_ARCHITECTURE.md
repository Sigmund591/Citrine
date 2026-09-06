# Citrine Web Architecture

This document details the architecture, design conventions, event protocol, and frontend implementation of Citrine's Web Interface subsystem (`web/` and `web/frontend/`). It serves as the primary technical reference for maintaining and extending the browser interface.

---

## 1. System Overview & Boundaries

Citrine's web subsystem provides a browser-based user interface that functions as an alternative or companion to the Textual terminal UI (`CitrineOS`), with full feature parity for agentic ReAct workflows.

```mermaid
graph TD
    subgraph Browser ["Web Frontend (React + TypeScript)"]
        UI[React UI Components]
        Red[Session Reducer]
        WS_Client[WebSocket Hook]
        UI -->|user actions| Red
        Red -->|client message| WS_Client
    end

    subgraph Backend ["FastAPI Server (web/)"]
        EP["FastAPI WebSocket /ws"]
        WS_Client <-->|JSON Events| EP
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
        Session --> Agent
        Session --> Kernel
        Session --> Scribe
        Agent -->|calls AgentUIBridge| Bridge
    end
```

### Clean Layering & Zero Core Modifications

- **Protocol Adherence**: The agent loop communicates exclusively through the [`AgentUIBridge`](file:///mnt/970_Evo/Projects/Citrine/src/agents/interfaces.py) protocol. Core agent logic (`ReActAgent`, `StreamHandler`, `KernelAdapter`) remains 100% untouched.
- **Import Boundary**: The `web/` package resides at the workspace root, preserving the layered architecture boundaries enforced by `import-linter` for `src/`.
- **Concurrency**: While the TUI runs a single session per terminal process, the web backend supports concurrent independent sessions (one per browser tab / connection).

---

## 2. Backend Architecture (`web/`)

The backend is composed of three core modules under `web/`:

### `web/bridge.py` — `WebUIBridge`

Implements the [`AgentUIBridge`](file:///mnt/970_Evo/Projects/Citrine/src/agents/interfaces.py) protocol by transforming every semantic UI lifecycle method into a serialized JSON event dictionary and pushing it into an `asyncio.Queue`:

- Non-blocking synchronous puts (`self._events.put_nowait(...)`) to seamlessly integrate with synchronous callbacks in `StreamHandler`.
- Supports both async blocking drain (`await drain()`) and sync queue polling (`drain_nowait()`).
- Provides a `status(...)` context manager matching the TUI's state push/pop semantics.

### `web/session.py` — `WebSession`

Encapsulates runtime state for a single WebSocket connection:

- Manages instances of `KernelAdapter`, `PromptBuilder`, `SessionLog`, `MemoryScribe`, `ToolExecutor`, and `ReActAgent`.
- Handles session initialization, workspace indexing, and session memory consolidation on teardown.
- Executes user turns asynchronously (`submit_message`) within cancelable asyncio tasks.
- Supports server-side slash commands (`/clear`, `/agent`, `/chat`, `/plan`).

### `web/server.py` — FastAPI Application & Endpoints

Provides the HTTP, REST, and WebSocket communication layer:

- **WebSocket Route (`/ws`)**: Accepts connections with optional `?session_id=` parameter. Manages concurrent reader (receiving client commands) and drainer (pushing queued bridge events) tasks.
- **REST Endpoints**:
  - `GET /api/sessions`: Returns list of stored sessions with timestamps, turns, and metadata.
  - `GET /api/sessions/{session_id}`: Fetches turns and message history for an archived session.
  - `DELETE /api/sessions/{session_id}`: Removes session log and associated checkpoints.
  - `GET /api/system`: Returns hardware metrics, pulled models, and memory statistics.
  - `POST /api/tts/stream`: Low-latency streaming speech synthesis. Streams NDJSON lines (`{"idx": int, "text": str, "audio": "<base64_wav>"}`) sentence-by-sentence via Kokoro. Chunk 0 arrives within ~350–400ms. Aborts background synthesis on client disconnect.
  - `POST /api/tts`: Monolithic in-memory WAV audio synthesis backed by a SHA-256 LRU cache.
- **Static SPA Hosting**: Serves the compiled React production bundle from `web/frontend/dist/` at the root path (`/`) and mounts static assets at `/assets`.
- **Graceful Lifecycle**: Pre-warms the Kokoro TTS pipeline in a background thread at server startup, handles client disconnects, task cancellation on user abort, and resource cleanup.

---

## 3. WebSocket Event Protocol

All communication between the FastAPI backend and the React frontend occurs via JSON frames over the WebSocket channel.

### Server $\to$ Client Events

| Event `type` | Payload Fields | Description |
| --- | --- | --- |
| `session_init` | `session_id`, `model` | Emitted upon successful WebSocket connection handshake. |
| `turn_start` | `turn_number` | Signals start of an execution turn. |
| `block_start` | `title`, `kind`, `style` | Initiates a content block (`thinking` or `agent`). |
| `chunk` | `text` | Streams incremental text chunks into active block. |
| `block_end` | — | Finalizes current thinking or agent block. |
| `tool_start` | `tool_call_id`, `name`, `target` | Opens a new tool execution panel. |
| `tool_stdout` | `tool_call_id`, `text` | Streams real-time stdout to an active tool panel. |
| `tool_end` | `tool_call_id`, `name`, `target`, `status` | Concludes tool execution with `success` or `error`. |
| `turn_response` | `content`, `title`, `next_steps` | Emits final synthesized response and next-step actions. |
| `turn_complete` | — | Concludes the full turn cycle and clears busy state. |
| `work_group_end` | — | Collapses the work group container for the turn. |
| `notice` | `text`, `level` (`info`\|`warning`\|`error`) | Inline notification notice. |
| `status` | `state`, `tps`, `ctx_pct` | Real-time agent status, throughput, and context budget. |
| `tool_budget` | `used`, `total` | Current tool execution count against the configured limit. |
| `telemetry` | `telemetry` | Execution metrics and token counters. |
| `directory_tree` | `path`, `content` | Renders a formatted directory tree representation. |
| `error` | `text` | System or protocol error message. |

### Client $\to$ Server Messages

| Message `type` | Payload Fields | Description |
| --- | --- | --- |
| `user_message` | `content` | Submits a prompt for agent execution. |
| `command` | `command` | Dispatches a slash command (e.g. `/clear`, `/agent`, `/plan`). |
| `abort` | — | Requests immediate cancellation of the active turn. |

---

## 4. Frontend Architecture (`web/frontend/`)

The web frontend is a single-page application built with **React 19**, **TypeScript**, and **Tailwind CSS v3**.

```text
web/frontend/src/
├── main.tsx                  # Application mount point
├── App.tsx                   # Three-pane layout & WebSocket orchestration
├── types.ts                  # Protocol schemas & UI state definitions
├── reducer.ts                # Session state machine (sessionReducer)
├── index.css                 # Tokyo Night design tokens, scrollbars, markdown styles
├── hooks/
│   ├── useSocket.ts          # WebSocket connection lifecycle & reconnect loop
│   └── useAutoScroll.ts      # Pinned scrolling with user-scroll-up detection
└── components/
    ├── SessionSidebar.tsx    # Left sidebar: session navigation, search, new session
    ├── ChatTimeline.tsx      # Central scrollable timeline of turns
    ├── AgentStatePanel.tsx   # Right drawer: memory stats, murmurs, tool history
    ├── DashboardBanner.tsx   # ASCII banner and workspace stats
    ├── CommandPalette.tsx    # Quick command dialog (Ctrl+P)
    ├── SlashHints.tsx        # Floating slash autocomplete menu
    ├── StatusBar.tsx         # Real-time state, model, TPS, context %, tool budget
    ├── PromptBar.tsx         # Auto-resizing textarea with Send/Stop toggle
    ├── WorkGroup.tsx         # Collapsible container for turn reasoning and tool calls
    ├── ThinkingBlock.tsx     # Collapsible reasoning block (auto-collapses on finalize)
    ├── ToolTerminal.tsx      # Terminal emulator block with stdout and status badge
    ├── AgentMessage.tsx      # Markdown response renderer, next-step pills, and streaming Web Audio TTS queue
    ├── UserMessage.tsx       # Right-aligned user chat bubble
    └── SystemNotice.tsx      # Styled alerts for info, warning, and error notices
```

### Design System & Tokyo Night Palette

The frontend ports the semantic palette from [`src/ui/theme.py`](file:///mnt/970_Evo/Projects/Citrine/src/ui/theme.py) into Tailwind tokens:

- **Backgrounds**: `bg` (`#1a1b26`), `surface` (`#24283b`), `surface-elevated` (`#292e42`), `surface-dim` (`#1f2335`)
- **Accents**: `primary` (`#7aa2f7`), `accent` (`#bb9af7`), `cyan` (`#7dcfff`)
- **States**: `success` (`#9ece6a`), `warning` (`#e0af68`), `error` (`#f7768e`)
- **Typography**: Inter for UI labels; JetBrains Mono for code blocks, terminals, and status indicators.

### Component Interaction Patterns

- **WorkGroup & Collapsible Panels**: Built using `@radix-ui/react-collapsible` for accessible, smooth expand/collapse transitions. The `WorkGroup` bundles intermediate thought blocks, tool executions, and notices, auto-collapsing once the agent delivers its final response.
- **Smart Auto-Scrolling**: The `useAutoScroll` hook monitors viewport proximity to bottom. Auto-scroll is locked to bottom during generation unless the user intentionally scrolls up to review prior content.
- **Command Palette & Discovery**: Accessible via `Ctrl+P`, allowing keyboard-first navigation and slash command invocation mirroring Textual's Command Palette.

---

## 5. Operations & Development Workflows

### Running Standalone (Production Mode)

The FastAPI server hosts the compiled static bundle directly:

```bash
# 1. Build frontend production assets
cd web/frontend
npm install
npm run build

# 2. Start the web server from workspace root
cd /mnt/970_Evo/Projects/Citrine
PYTHONPATH=. .venv/bin/python -m web
```

The interface is served at **`http://127.0.0.1:8000`**.

### Development Mode (Vite Hot-Reload)

For rapid frontend development with instant HMR:

```bash
# Terminal 1: Start backend
cd /mnt/970_Evo/Projects/Citrine
PYTHONPATH=. .venv/bin/python -m web

# Terminal 2: Start Vite dev server
cd /mnt/970_Evo/Projects/Citrine/web/frontend
npm run dev
```

Open **`http://localhost:5173`**. Vite automatically proxies WebSocket traffic (`/ws`) to `ws://127.0.0.1:8000`.

### Testing

Unit tests for the web bridge protocol reside in `tests/web/`:

```bash
PYTHONPATH=. .venv/bin/python -m pytest tests/web/ -v
```

All tests use pytest-asyncio and mock the event pump without spawning network sockets.
