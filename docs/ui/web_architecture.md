# Web Architecture

How the Citrine web interface (`web/` and `web/frontend/`) works.

---

## 1. Overview

The web UI is a browser-based alternative to the Textual terminal UI. They both use the exact same agent engine.

```mermaid
graph TD
    subgraph Browser ["Web Frontend (React 19)"]
        UI[React UI]
        Red[Session Reducer]
        WS_Client[useSocket]
        Audio[Web Audio Queue]
        UI -->|user actions| Red
        Red -->|client message| WS_Client
        UI -->|fetch /api/tts/stream| Audio
    end

    subgraph Backend ["FastAPI Server (web/)"]
        EP["FastAPI /ws"]
        REST["FastAPI REST"]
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
        Executor[ToolExecutor]
        Session --> Agent
        Session --> Kernel
        Session --> Scribe
        Session --> Executor
        Agent -->|calls AgentUIBridge| Bridge
    end
```

### Keep the Core Clean

- **No core changes:** The agent loop (`ReActAgent`) has no idea if it's talking to a terminal or a browser. It just calls methods on `AgentUIBridge`.
- **Boundaries:** The `web/` folder sits at the root so it doesn't pollute the `src/` backend.
- **Async native:** Unlike the TUI (which uses OS threads), the web backend runs sessions in native asyncio tasks. We use an `asyncio.Queue` to safely pass messages from the agent loop to the WebSocket.

---

## 2. The Backend (`web/`)

### `web/bridge.py`

This converts Python UI methods into JSON events for the WebSocket.

- **Non-blocking:** We use `queue.put_nowait(...)` so the agent loop never stalls waiting for the network.
- **Human Approval:** Manages the gate for dangerous tools. If the user doesn't respond or the socket drops, it defaults to `"reject"` to prevent runaway tools.

### `web/reconstruction.py`

Pure-function ViewModel projection:

- **History Recovery:** `reconstruct_turns_from_events` transforms raw `SessionLog` and `TurnEvent` streams into the exact nested JSON turn structure expected by the React frontend, handling diff extraction, thinking block deduplication, and system notice severity formatting.

### `web/session.py`

Holds the state for a single browser tab.

- **Isolated State:** Each session gets its own `ReActAgent`, `MemoryScribe`, and `ToolExecutor`.
- **Slash Commands:** Handles commands like `/clear`, `/chat`, and `/plan`.

### `web/session_store.py`

Single source of truth for session disk persistence and rollbacks.

- **Disk Queries:** `list_sessions`, `load_session_log`, `load_session_history`, and `delete_session` read and manage turn directories without touching runtime session instances. Includes title extraction and in-memory title caching.
- **Unified Rollbacks:** `rollback_session` unifies workspace checkpoint restoration, turn directory pruning, and session log re-serialization across both active WebSocket sessions and offline REST calls.

### `web/system_telemetry.py`

Probes hardware, OS, memory, and model backends for dashboard inspection.

- **Model Discovery:** `get_pulled_models` queries local Ollama tags and merges configured backend models from `config.yaml`.
- **System & Memory Metrics:** `get_system_info` and `get_memory_metrics` inspect disk-backed memory files (`MEMORY.md`, `USER.md`), skill manifests, murmurs, and active tool registries without tangling with WebSocket connection state.

### `web/state.py`

In-memory active session registry:

- **Single Authority:** Holds `ACTIVE_SESSIONS: dict[str, WebSession]` and `get_active_session()`, providing shared session references across REST routers and WebSocket handlers without circular imports.

### `web/security.py`

Origin verification and CSRF/CSWSH defense:

- **Origin Validation:** `is_allowed_origin` checks `Origin` and `Referer` against local hostnames and `web.allowed_origins`.
- **Fetch Metadata Defense:** `validate_origin_middleware` inspects `Sec-Fetch-Site: cross-site` to drop cross-site mutating requests even when referrers are stripped.

### `web/audio_service.py`

On-demand and streaming TTS delivery:

- **LRU Audio Caching:** Keyed on the SHA-256 hash of prompt text to deliver instant responses on repeated playback clicks.
- **Streaming Pipeline:** `POST /api/tts/stream` emits chunked NDJSON lines containing base64 WAV frames for sub-400ms first-chunk playback.
- **Pre-warming:** `prewarm_tts` loads Kokoro in a background thread during app startup.

### `web/api_router.py`

REST API router for sessions, system telemetry, models, and capabilities:

- **Session Lifecycle:** Endpoints for `/api/sessions` listing, creation, history retrieval, deletion, and turn rollbacks.
- **System & Capabilities:** Manages slash command registries, system telemetry endpoints, runtime model selection, and tool/skill enablement toggles.

### `web/ws_handler.py`

WebSocket protocol handler and event loop:

- **Connection Lifecycle:** Validates origin headers, binds `WebSession`, and emits the initial `session_init` handshake packet.
- **Async Event Drainer:** Runs a background task continuously draining `session.bridge.drain()` into JSON WebSocket frames.
- **Message Dispatcher:** Parses and routes client actions (`user_message`, `command`, `approval_response`, `abort`, `rollback_turn`, `select_model`, `toggle_tool`, `toggle_skill`).

### `web/server.py`

Lightweight FastAPI application orchestrator:

- **App Assembly:** Initializes `FastAPI`, attaches security middleware, mounts `api_router`, `audio_router`, and routes `/ws`.
- **Static Asset Serving:** Serves the built React SPA (`index.html`) at root and static bundles under `/assets`.
- **Backward-Compatible Facade:** Re-exports canonical instances (`ACTIVE_SESSIONS`, `is_allowed_origin`, `main`) for test suites and entry points.

---

## 3. The Event Protocol

All `/ws` traffic is JSON.

### Server $\to$ Client

- **`turn_start` / `turn_complete`:** Wraps a turn.
- **`block_start` / `chunk` / `block_end`:** Streams thinking or agent text.
- **`tool_start` / `tool_stdout` / `tool_end`:** Streams terminal output for running tools.
- **`approval_request`:** Pauses the agent and asks the user to approve a gated tool (includes diffs).
- **`status`:** Real-time TPS and context budget metrics.

### Client $\to$ Server

- **`user_message`:** Standard chat prompt.
- **`command`:** Slash commands.
- **`abort`:** Kill the current turn.
- **`approval_response`:** The user's `approve` or `reject` decision.

---

## 4. The Frontend (`web/frontend/`)

Built with React 19, TypeScript, and Tailwind CSS.

### The Reducer (`reducer.ts`)

We use a single pure state machine (`sessionReducer`).

- **Human-in-the-Loop:** Approvals are baked directly into the tool block. When an `approval_request` hits, the tool card expands and demands a click. Once clicked, it resolves in place without duplicating blocks.
- **Turn Rollback:** Hitting the rewind button drops all subsequent turns from state and re-populates the prompt bar so you can edit your last message.

### Model Selection

We split provider and model selection to keep the UI clean:

1. **Provider Selector:** Pick the backend (OpenRouter, Ollama, etc.).
2. **Model Selector:** Only shows models for the active provider.

### Audio Pipeline (TTS)

When you click "Read":

1. We kill any currently playing audio so voices don't overlap.
2. We hit `/api/tts/stream`.
3. The server streams back audio chunks via NDJSON.
4. We feed the chunks directly into the browser's `AudioContext` queue. Playback starts in ~350ms while the rest of the sentence is still generating.

### Themes

We use CSS variables mapped to Tailwind opacity modifiers so colors stay consistent.

**The Alchemical Collection:**

1. **Rubedo:** Red wine canvas, crimson accents.
2. **Albedo:** High-clarity white/slate.
3. **Nigredo:** OLED black, electric violet.
4. **Emerald Tablet:** Deep malachite green.

**The Developer Collection:**
5. **Tokyo Night:** (Default) Neon-noir twilight.
6. **Catppuccin Mocha:** Warm mocha slate.
7. **Nord:** Arctic cool.
8. **Dracula:** Vampiric dark purple.
9. **Gruvbox Dark:** Sepia-charcoal.
10. **Rosé Pine:** Muted dark pine.
11. **One Dark Pro:** Balanced slate.

---

## 5. How to Run It

### Production Mode

The server hosts the compiled frontend directly:

```bash
cd web/frontend
npm install && npm run build
cd ../..
PYTHONPATH=. .venv/bin/python -m web
```

Open **`http://127.0.0.1:8000`**.

### Development Mode (Hot-Reload)

```bash
# Terminal 1: Backend
PYTHONPATH=. .venv/bin/python -m web

# Terminal 2: Frontend
cd web/frontend
npm run dev
```

Open **`http://localhost:5173`**. Vite will auto-proxy the API traffic.
