# Web Architecture

---

## 1. Overview

The web interface is a browser alternative to the Textual TUI. Both interfaces drive the identical agent engine (`src/agents/agent_loop.py`) via the `AgentUIBridge` abstraction.

```mermaid
graph TD
    subgraph Browser ["Web Frontend (React 19 + TypeScript)"]
        URL["Browser URL (?session_id=) [Tier 1: Nav SSOT]"]
        WS_Client["useSocket Hook"]
        Red["Session Reducer [Tier 2: Runtime SSOT]"]
        Cache["useSessionsCache & useModelsCache [Tier 3: Cache]"]
        AudioCtx["AudioPlaybackContext & Provider [Tier 4: Audio]"]
        UI["React UI (App, Timeline, Sidebar, Modals)"]

        URL -->|drives session connection| WS_Client
        URL -->|highlights active session| Cache
        WS_Client <-->|JSON event frames| Red
        Red -->|turn_complete / session_init| Cache
        Red -->|live status & memory| UI
        UI -->|user prompts / commands| WS_Client
        UI -->|read aloud| AudioCtx
    end

    subgraph Backend ["FastAPI Web Layer (src/web/)"]
        WS_Handler[ws_handler.py]
        REST[api_router.py]
        State[state.py: ACTIVE_SESSIONS]
        Store[session_store.py: Web Session Store]
        Sec[security.py: CORS & Sec-Fetch-Site]
        AudioSvc[audio_service.py: Kokoro Cache]
        WS_Client <-->|JSON frames| WS_Handler
        Cache <-->|HTTP GET /api/sessions & /api/models| REST
        AudioCtx <-->|POST /api/tts/stream NDJSON| AudioSvc
    end

    subgraph Core ["Citrine Core (src/)"]
        Agent[ReActAgent]
        LLM[LLMAdapter]
        Scribe[MemoryScribe]
        Workspace[WorkspaceContext]
        WS_Handler --> Agent
        Agent --> LLM
        Agent --> Scribe
        Agent --> Workspace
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
| `session.py` | Manages live `WebSession` lifecycle, owning runtime instances of `ReActAgent`, `MemoryScribe`, and `WorkspaceContext`. |
| `ws_handler.py` | WebSocket lifecycle: validates origin headers, emits `session_init` handshakes, runs the background event drainer, and routes client actions. |
| `api_router.py` | REST endpoints for session CRUD, capabilities management, model discovery, and system telemetry. |
| `audio_service.py` | Server-side TTS endpoint streaming chunked base64 WAV frames via NDJSON, backed by `src.audio.tts_engine` LRU cache. |
| `reconstruction.py` | Pure-function ViewModel projection: transforms raw `SessionLog` events into nested turn JSON for React. |

### Session Store Architecture

Two modules split session responsibilities:

- **`src/memory/session_store.py`:** Core disk persistence authority. Manages disk queries (`list_disk_sessions`), session deletion (`delete_disk_session`), title caching (`_SESSION_TITLE_CACHE`), relative timestamp calculations (`relative_time`), and atomic presentation snapshots.
- **`src/web/session_store.py`:** Web runtime orchestrator. Merges live memory sessions (`ACTIVE_SESSIONS`) with on-disk records, coordinates turn reconstruction for frontend view models, and handles HTTP/WebSocket payloads. Deletion delegates directly to `src.memory.session_store.delete_disk_session`.

### REST API Highlights (`api_router.py` & `audio_service.py`)

- **Low-Latency Streaming TTS (`POST /api/tts/stream`):** Synthesizes speech incrementally, yielding newline-delimited JSON (NDJSON) chunks conforming to `TTSStreamChunk`:

  ```json
  {"idx": 0, "text": "Sentence one.", "audio": "<base64_wav>"}
  ```

  Chunk 0 arrives in ~400ms, enabling low-latency web playback while the rest of the text is generated in the background. Responses are cached by SHA-256 hash in `_TTS_CACHE`.
- **Capability Scoping & Global Fanout:** `POST /api/system/capabilities/toggle` and `toggle-all` can target a single active session or update default templates for future sessions. When `fanout=True`, default changes are immediately broadcast across all currently live sessions.
- **Other Routes:** `GET/POST /api/sessions`, `GET /api/sessions/{id}/history`, `GET /api/commands`, `GET /api/system/info`, `GET /api/system/state`, `GET /api/system/capabilities`, `GET /api/models`, `POST /api/models/select` (accepts target `model`, optional `backend`, and `reasoning_effort`), and the non-streaming `POST /api/tts`.
- **Offline Session Rollback (`POST /api/sessions/{session_id}/rollback`):** Reverts workspace state and session logs for any session on disk, even when the session is closed and not loaded into memory.
- **Deletion Fencing & Async Shielding (`DELETE /api/sessions/{session_id}`):** When a session is deleted, Citrine adds the ID to `DELETED_SESSION_IDS` to block reconnection attempts, awaits active background writers, and executes the deletion under `asyncio.shield()` so network disconnects do not corrupt the filesystem mid-write.

---

## 3. WebSocket Event Protocol

All communication over `/ws` uses structured JSON frames.

### Server $\to$ Client

Every server frame validates against `WSEventMessage` in `src/web/schemas.py` and carries a monotonic `seq` where order matters.

- `session_init`: Handshake payload with session ID, model, backend, `reasoning_effort`, slash commands, tools, skills, disabled tools and skills, busy flag, memory telemetry, and the reconstructed `turns` for the reconnecting client. Available modes align with `SUPPORTED_MODES` (`agent`, `chat`, `plan`) in `src.core.commands`.
- `turn_start` / `set_turn` / `turn_response` / `turn_complete` / `work_group_end`: Turn boundaries, the active skill, the final answer (`content`, `next_steps`, `tps`), and the end of the collapsible work group.
- `block_start` / `chunk` / `block_end`: Streams incremental thinking blocks or assistant narration. The client coalesces `chunk` frames before they reach the reducer (see [Streaming Render Pipeline](#42-streaming-render-pipeline)).
- `tool_start` / `tool_stdout` / `tool_end` / `tool_budget`: Real-time terminal stdout for executing tools, and the used/total tool budget.
- `approval_request` / `approval_resolved`: Pauses execution for gated tools with a unified diff, then reports the decision.
- `status` / `telemetry`: Live tokens-per-second, agent state, context budget, context fill ratio percentage (`ctx_pct` calculated by `WebUIBridge.print_simple_telemetry` via `calculate_metrics` and rendered on the status bar), and workspace memory telemetry.
- `model_changed` / `capabilities_updated`: Active model, backend, and `reasoning_effort` switches, and tool or skill enable state changes.
- `turn_rollback`: Result of a rollback, with the pruned `turns` list.
- `user_message`: Echo of a submitted prompt for other connected clients.
- `notice` / `error`: Info, warning, or error text (`level`).
- `clear_timeline` / `toggle_sidebar`: UI directives triggered by slash commands.
- `session_closing`: The session is shutting down.

### Client $\to$ Server

- `user_message`: Submits a prompt to initiate a turn.
- `command`: Dispatches any slash command through `src.core.commands` (for example `/chat`, `/plan`, `/clear`, `/undo`).
- `approval_response`: Resolves a gated tool request with `approve` or `reject`.
- `rollback_turn`: Rolls back workspace files and session logs to a specified historical turn.
- `abort`: Halts an ongoing turn immediately.
- `select_model`: Dynamically selects active LLM and backend provider for the active session.
- `toggle_tool` / `toggle_all_tools`: Toggles tool execution permissions for the active session.
- `toggle_skill` / `toggle_all_skills`: Activates or deactivates skill playbooks for the active session.

---

## 4. Frontend Architecture (`src/web/frontend/`)

Built with React 19, TypeScript, and Tailwind CSS. The client enforces a strict four-tier state architecture to prevent duplicate state and synchronization drift.

### 4.1 Four-Tier State Architecture

```mermaid
graph TD
    subgraph Tier1 [Tier 1: Navigation SSOT]
        URL["Browser URL (?session_id=)"]
    end

    subgraph Tier2 [Tier 2: Runtime Stream SSOT]
        WS["useSocket.ts"]
        Reducer["sessionReducer (reducer.ts)"]
        WS <--> Reducer
    end

    subgraph Tier3 [Tier 3: Server Data Cache]
        Sessions["useSessionsCache (useSyncExternalStore)"]
        Models["useModelsCache (useSyncExternalStore)"]
    end

    subgraph Tier4 [Tier 4: Declarative Audio & Ephemeral UI]
        Audio["AudioPlaybackContext (Speech Streaming)"]
        UI["Modals, Drawers, PromptBarRef"]
    end

    URL -->|sole authority| WS
    URL -->|active highlight| Sessions
    Reducer -->|turn_complete / session_init invalidates| Sessions
    Reducer -->|live telemetry| UI
    UI -->|speech playback| Audio
```

#### Tier 1: Navigation SSOT ([`App.tsx`](../../src/web/frontend/src/App.tsx))

The browser URL query parameter (`?session_id=...`) is the sole authority for session identity and view routing:

- **Zero State Duplication:** Eliminates split `currentSessionId` or `homeView` boolean state flags.
- **Derived View State:** Active session view is derived directly from `Boolean(urlSessionId)`.
- **Browser History Integration:** A native `popstate` listener synchronizes browser Back and Forward navigation directly into React state.
- **Cold-Start Adoption:** Initial visits to `/` connect to a warm WebSocket session; submitting a prompt or clicking an interactive suggestion adopts the session into the URL directly without page reloads.

#### Tier 2: Stream & Turn Runtime ([`reducer.ts`](../../src/web/frontend/src/reducer.ts) + [`useSocket.ts`](../../src/web/frontend/src/hooks/useSocket.ts))

Live agent execution runs through a deterministic reducer (`sessionReducer`):

- **Sequence Fencing:** Discards duplicate or out-of-order events using monotonic sequence numbers (`seq`).
- **Chunk Batching:** `useSocket` routes `chunk` events through a `ChunkBatcher` instead of dispatching each one. Non-chunk events are never batched.
- **Approval Gate:** Inline approval cards render within executing tool blocks, delivering diffs and argument inspector controls.
- **Turn Rollback:** Rolling back prunes downstream turns from local memory and populates the prompt input via `PromptBarRef`.

#### Tier 3: Server Data Caching ([`useSessionsCache.ts`](../../src/web/frontend/src/hooks/useSessionsCache.ts) + [`useModelsCache.ts`](../../src/web/frontend/src/hooks/useModelsCache.ts))

Server state operates as a stale-while-revalidate cache backed by React 19 `useSyncExternalStore`:

- **Event-Driven Invalidation:** `useSessionsCache` invalidates strictly on authoritative WebSocket events (`session_init`, `turn_complete`) and REST deletions. Zero background polling intervals.
- **Shared Model Registry:** `useModelsCache` deduplicates `/api/models` queries, sharing registry data between `ModelSelector` and `CommandPalette` (`Ctrl+K`/`Ctrl+P`) without redundant fetches.
- **Generational Tracking:** In-flight request deduplication and generational tokens automatically discard stale async responses.

#### Tier 4: Declarative Audio & Ephemeral UI

- **Declarative Audio Context ([`AudioPlaybackContext.tsx`](../../src/web/frontend/src/context/AudioPlaybackContext.tsx)):** Encapsulates speech streaming (`POST /api/tts/stream`), base64 WAV chunk decoding, Web Audio API queue management, and browser SpeechSynthesis fallback into a unified React context provider.
- **Turn-Bound Concurrency:** Manages active speech by speaker ID (`turn-{turnNumber}`, `dashboard-murmur`) with active visual feedback (pulsing equalizer badge and accent border ring in `AgentMessage.tsx`).
- **Automatic Lifecycle Halting:** Audio stops automatically upon session switch or component unmount via effect cleanups, eliminating manual `stopAllTTS()` callouts.
- **Direct Ref Input Population:** `PromptBar` exposes `PromptBarRef` (`useImperativeHandle`) for setting text on turn rollback, eliminating root tree re-renders from dummy counter keys.

### 4.2 Streaming Render Pipeline

Models now stream at 120 to 1,000 tok/s. The server emits roughly one `chunk` event per token, and three layers keep the browser from drowning in them:

#### Chunk Batching ([`chunkBatcher.ts`](../../src/web/frontend/src/hooks/chunkBatcher.ts))

Before this layer, every token rebuilt `turns[]` and `blocks[]` in the reducer. `ChunkBatcher` concatenates chunk text and flushes once per animation frame, so dispatches are capped at the display refresh rate.

- **Timer Fallback:** A 50 ms timeout flushes alongside `requestAnimationFrame`. Backgrounded tabs suspend rAF, and the timer keeps text from piling up there.
- **Ordering:** `useSocket` calls `flush()` before dispatching any non-chunk event, so buffered text always lands before a following `block_end`, `tool_start`, or `turn_complete`.
- **Sequence Fencing:** The flushed event carries the highest buffered `seq`, which keeps reducer dedup consistent.
- **Teardown:** `discard()` drops the buffer on abort or disconnect, because those chunks belong to a dead stream.

#### Incremental Markdown ([`markdownSegmenter.ts`](../../src/web/frontend/src/utils/markdownSegmenter.ts) + [`StreamingAgentBlock.tsx`](../../src/web/frontend/src/components/StreamingAgentBlock.tsx))

Re-parsing the whole message on every tick is O(N²) over a stream. `splitMarkdownSegments(content, finalized)` partitions the text into stable segments and one open trailing segment.

- **Stable Segments:** Closed paragraphs, headings, closed code fences, complete lists, and complete GFM tables. Each renders through `React.memo` (`MemoizedMarkdownSegment`), so only the trailing segment re-parses as tokens arrive.
- **Deferred Highlighting:** `rehype-highlight` is skipped on an open trailing segment until its fence closes or the stream finalizes. Parse cost for an open code block dropped about 75% (4.21 ms to 1.03 ms in the benchmark).
- **Table Integrity:** A table is never split across segments before its terminating blank line, so `remark-gfm` always sees the whole table.

#### Auto-Scroll ([`useAutoScroll.ts`](../../src/web/frontend/src/hooks/useAutoScroll.ts))

The hook follows the tail while streaming, but it must not fight a user who scrolled up to read.

- **Latched Detach:** Once the user scrolls more than `threshold` px from the bottom, `userScrolledUpRef` stays set. It clears only when they scroll back into the threshold or hit jump-to-bottom. Content growth can no longer re-attach it.
- **Verify Before Write:** `scrollToBottom` re-checks the DOM offset right before writing, so a queued rAF from before the detach cannot snap the view back.
- **Viewport Preservation:** While detached, `savedTopRef` is reapplied in the layout effect, `ResizeObserver`, and `MutationObserver` callbacks. Blocks growing below the fold do not shift what the user is reading.

#### Benchmark Gates

The browser benchmarks in `src/web/frontend/tests/browser/` simulate 100 to 1,000 tok/s streams and assert hard limits for allocations per stream-second, parse time per tick (16.67 ms frame budget), WebSocket P99 latency, and auto-scroll snap-backs. They run inside `npm test`. Thresholds and measurements live in [`performance_audit.md`](../ops/performance_audit.md#5-web-ui-streaming-srcwebfrontendtestsbrowser).

### 4.3 Theming

Palettes live in one place: the hex values in [`themes.ts`](../../src/web/frontend/src/themes.ts). Everything else derives from them.

- **Primitives:** `npm run generate:themes` writes `src/theme.generated.css` with per-theme OKLCH channels (`--c-bg: 0.1857 0.0223 292.42`) and a `color-scheme`. It runs before `dev` and `build`. Don't edit the generated file; a test fails if it drifts. The script needs Node 22.18 or newer.
- **Semantic and component tokens:** `src/tokens.css` maps primitives to roles (`--color-text-muted`, `--color-focus-ring`) and to component bindings (`--code-*`, `--chart-*`, `--scrollbar-*`). New styles should bind to these, not to raw colors.
- **Tailwind:** utilities such as `bg-surface/60` read the primitives as `oklch(var(--c-surface) / <alpha-value>)`.
- **No flash on load:** an inline script in `index.html` sets `data-theme` from `localStorage` before first paint. `applyTheme()` validates it once the bundle loads.
- **Widgets:** `InteractiveWidget` iframes can't see the host stylesheet. The host injects its resolved colors under the `--c-bg`, `--c-surface`, `--c-text`, `--c-text-bright`, `--c-accent`, `--c-primary` and `--c-rule` names, as full colors rather than channels.
- **Contrast gates:** `tests/themeContrast.test.ts` requires 4.5:1 for text and status colors and 3:1 for `accent-bright` and `rule-strong`, against both `bg` and `surface`, in every theme. Use `border-rule-strong` for control boundaries; `border-rule` and `border-rule-subtle` are decorative dividers.

### 4.4 Visual Widgets & Sandboxed Execution

The Web UI embeds self-contained widgets (declarative charts, interactive mini-apps, and SVG vector maps) inside assistant turns without leaking styles or breaking streaming stability.

- **Interactive Widgets Skill (`interactive-widgets`):** Detailed schemas, templates, theme variable bindings, and timer rules live in `skills/creative/interactive-widgets/SKILL.md`. Loading this skill via `load_skill("interactive-widgets")` gives models complete examples without consuming prompt tokens at startup.
- **Classification Service (`widgetMatcher.ts`):** `classifyWidget` inspects code fence languages and AST child strings across both `AgentMessage` and `StreamingAgentBlock`. It identifies declarative charts (`widget:chart`, `json:chart`), explicit interactive widgets (`widget:html`, `widget:map`, `widget:svg`), and auto-promotes HTML blocks containing `<script>`, `onclick`, `<svg>`, or `<canvas>`. `isWidgetPre` prevents `<pre>` from wrapping widgets in standard code blocks.
- **XML Tag Sanitization (`sanitizeMarkdownContent`):** Local models sometimes emit pseudo-XML blocks (`<widget:html>...</widget>`) instead of markdown fences. `widgetMatcher.sanitizeMarkdownContent()` converts these and open streaming tails into valid code fences before markdown rendering, preventing parser crashes.
- **Iframe Sandboxing (`InteractiveWidget.tsx`):** Mini-apps run inside a sandboxed iframe (`sandbox="allow-scripts allow-forms allow-popups allow-modals"`) using `srcDoc`. The host injects active theme tokens as CSS variables (`--c-*`) and isolates window messaging via strict origin checks (`event.source === iframeRef.current?.contentWindow`). A full-screen button expands the iframe into a modal view.
- **Jitter Elimination & Height Deadband:** High-frequency timers and stopwatches (60fps rAF loops) can cause subpixel layout shifts. To prevent vertical oscillation loops where the iframe resizes and re-centers content continuously:
  1. `ResizeObserver` in the iframe debounces height notifications (120ms).
  2. Both the iframe and the host component enforce an 8px deadband threshold: height delta under 8px is ignored.
  3. `InteractiveWidget` injects `* { font-variant-numeric: tabular-nums; }` to keep numeric glyphs fixed-width, and clamps containers (`.card { max-width: 100%; overflow: hidden; }`) to prevent blowout.
  4. An internal `MutationObserver` sanitizes unfloored float seconds (for example `01:30.1197000` becomes `01:30`).
- **Lifecycle & Memoization:** `AgentMessage` and prior turn rows in `ChatTimeline` are memoized with custom comparators. New streaming chunks in an active turn never re-render or remount previous turn iframes, keeping running timers and widget state intact.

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
