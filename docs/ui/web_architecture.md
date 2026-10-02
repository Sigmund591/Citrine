# Web Architecture

---

## 1. Overview

The web interface is a browser alternative to the Textual TUI. Both interfaces drive the identical agent engine (`src/agents/agent_loop.py`) via the `AgentUIBridge` abstraction.

```mermaid
graph TD
    subgraph Browser ["Web Frontend (React 19 + TypeScript)"]
        UI[React UI]
        Red[Session Reducer]
        WS_Client[useSocket Hook]
        Audio[Web Audio Queue]
        UI -->|user actions| Red
        Red -->|client message| WS_Client
        UI -->|fetch /api/tts/stream| Audio
    end

    subgraph Backend ["FastAPI Web Layer (src/web/)"]
        WS_Handler[ws_handler.py]
        REST[api_router.py]
        State[state.py: ACTIVE_SESSIONS]
        Store[session_store.py: Web Session Store]
        Sec[security.py: CORS & Sec-Fetch-Site]
        AudioSvc[audio_service.py: Kokoro Cache]
        WS_Client <-->|JSON frames| WS_Handler
        UI <-->|HTTP / NDJSON| REST
        UI <-->|streaming WAV| AudioSvc
    end

    subgraph Core ["Citrine Core (src/)"]
        Agent[ReActAgent]
        LLM[LLMAdapter]
        Scribe[MemoryScribe]
        Executor[ToolExecutor]
        WS_Handler --> Agent
        Agent --> LLM
        Agent --> Scribe
        Agent --> Executor
    end
```

### Separation of Concerns

- **Zero Core Contamination:** The agent loop (`ReActAgent`) has no web-specific dependencies. It dispatches events through `AgentUIBridge`.
- **Async Event Queues:** While the TUI manages OS threads, the web layer runs natively on the asyncio event loop. `WebUIBridge` buffers agent events into an `asyncio.Queue` that is drained directly into WebSocket frames.

---

## 2. Backend Domain Modules (`src/web/`)

| Module | Responsibility |
| --- | --- |
| `server.py` | Thin FastAPI application orchestrator. Configures security middleware, mounts routers, and serves compiled SPA static assets. |
| `state.py` | Single authority for active sessions (`ACTIVE_SESSIONS: dict[str, WebSession]`). Shared across REST routers and WebSocket handlers without circular imports. |
| `security.py` | Origin verification (`is_allowed_origin`) and CSRF/CSWSH mitigation via `validate_origin_middleware` inspecting `Sec-Fetch-Site: cross-site`. |
| `session_store.py` | Web session orchestrator. Merges in-memory active sessions (`ACTIVE_SESSIONS`) with disk metadata from `src.memory.session_store`, drives turn reconstruction, and coordinates HTTP/WebSocket payloads. |
| `session.py` | Manages live `WebSession` lifecycle, owning runtime instances of `ReActAgent`, `MemoryScribe`, and `ToolExecutor`. |
| `ws_handler.py` | WebSocket lifecycle: validates origin headers, emits `session_init` handshakes, runs the background event drainer, and routes client actions. |
| `api_router.py` | REST endpoints for session CRUD, capabilities management, model discovery, and system telemetry. |
| `audio_service.py` | Server-side TTS endpoint streaming chunked base64 WAV frames via NDJSON, backed by `src.audio.tts_engine` LRU cache. |
| `system_telemetry.py` | Telemetry forwarder querying canonical `src.core.probes`. |
| `reconstruction.py` | Pure-function ViewModel projection: transforms raw `SessionLog` events into nested turn JSON for React. |

### Session Store Architecture

Two modules split session responsibilities:

- **`src/memory/session_store.py`:** Core disk persistence authority. Manages disk queries (`list_disk_sessions`), title caching (`_SESSION_TITLE_CACHE`), relative timestamp calculations (`relative_time`), and atomic presentation snapshots.
- **`src/web/session_store.py`:** Web runtime orchestrator. Merges live memory sessions (`ACTIVE_SESSIONS`) with on-disk records, coordinates turn reconstruction for frontend view models, and handles HTTP/WebSocket payloads.

### REST API Highlights (`api_router.py` & `audio_service.py`)

- **Low-Latency Streaming TTS (`POST /api/tts/stream`):** Synthesizes speech incrementally, yielding newline-delimited JSON (NDJSON) chunks conforming to `TTSStreamChunk`:

  ```json
  {"idx": 0, "text": "Sentence one.", "audio": "<base64_wav>"}
  ```

  Chunk 0 arrives in ~400ms, enabling low-latency web playback while the rest of the text is generated in the background. Responses are cached by SHA-256 hash in `_TTS_CACHE`.
- **Capability Scoping & Global Fanout:** `POST /api/system/capabilities/toggle` and `toggle-all` can target a single active session or update default templates for future sessions. When `fanout=True`, default changes are immediately broadcast across all currently live sessions.
- **Offline Session Rollback (`POST /api/sessions/{session_id}/rollback`):** Reverts workspace state and session logs for any session on disk, even when the session is closed and not loaded into memory.
- **Deletion Fencing & Async Shielding (`DELETE /api/sessions/{session_id}`):** When a session is deleted, Citrine adds the ID to `DELETED_SESSION_IDS` to block reconnection attempts, awaits active background writers, and executes the deletion under `asyncio.shield()` so network disconnects do not corrupt the filesystem mid-write.

---

## 3. WebSocket Event Protocol

All communication over `/ws` uses structured JSON frames.

### Server $\to$ Client

- `session_init`: Handshake payload returning session ID, active tools, skills, and configuration.
- `turn_start` / `turn_complete`: Delimits turn execution boundaries.
- `block_start` / `chunk` / `block_end`: Streams incremental thinking blocks or assistant narration.
- `tool_start` / `tool_stdout` / `tool_end`: Streams real-time terminal stdout for executing tools.
- `approval_request`: Pauses execution for gated tools, delivering unified diffs for interactive approval.
- `status`: Delivers live tokens-per-second (TPS) and context budget metrics.

### Client $\to$ Server

- `user_message`: Submits a prompt to initiate a turn.
- `command`: Dispatches slash commands (`/chat`, `/plan`, `/clear`, `/undo`) via canonical action dispatch.
- `approval_response`: Resolves a gated tool request with `approve` or `reject`.
- `rollback_turn`: Rolls back workspace files and session logs to a specified historical turn.
- `abort`: Halts an ongoing turn immediately.

---

## 4. Frontend Architecture (`src/web/frontend/`)

Built with React 19, TypeScript, and Tailwind CSS.

### State Machine (`reducer.ts`)

State runs through a deterministic reducer (`sessionReducer`):

- **Approval Gate:** Approval cards render inline within tool blocks. Clicking approve or reject resolves the action without duplicate UI elements.
- **Turn Rollback:** Triggering a rollback prunes downstream turns from local state and populates the prompt bar with the targeted turn's input.

### Low-Latency Audio Streaming

When clicking "Read" on an agent response:

1. Active audio playback cancels immediately.
2. The browser initiates a streaming request to `POST /api/tts/stream`.
3. The server synthesizes sentences incrementally and streams base64 WAV frames over NDJSON.
4. The frontend feeds chunks into the browser's `AudioContext` queue, starting playback in ~400ms.

---

## 5. Running the Web Interface

The web stack is an optional extra. Install it with `pip install -e ".[web]"` (or `pip install "citrine[web]"`). Running the server without it prints `WEB_DISABLED_NOTICE` and exits 1 instead of throwing `ModuleNotFoundError`; `src/core/probes.is_web_available()` drives that check.

### Production Mode

FastAPI serves the precompiled SPA directly from `src/web/frontend/dist`:

```bash
# Build frontend bundle
cd src/web/frontend
npm install && npm run build
cd ../..

# Run FastAPI production server (either entrypoint works)
citrine web
# or: uv run python -m src.web
```

Open **`http://127.0.0.1:8000`**.

### Development Mode (Vite Hot-Reload)

```bash
# Terminal 1: Backend
uv run python -m src.web

# Terminal 2: Frontend dev server
cd src/web/frontend
npm run dev
```

Open **`http://localhost:5173`**. Vite automatically proxies API and WebSocket requests to `127.0.0.1:8000`.
