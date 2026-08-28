# Citrine UI Conventions

This document captures the current User Interface (UI) conventions and patterns used in the Citrine TUI. It serves as a reference for agents and developers modifying or extending the interface.

## 1. Framework & Core Architecture

- **Framework**: Citrine uses the `textual` framework for Python.
- **Entry Point**: `main.py` is the orchestrator and defines the root `App` subclass (`CitrineOS`).
- **Mixins & Controllers**: `CitrineOS` maintains a clean separation between UI routing and domain controllers:
  - `UIBridgeMixin` (`src/ui/bridge.py`) — thread-safe UI update routing (message dispatcher).
  - `MessageHandlersMixin` (`src/ui/mixins/message_handlers_mixin.py`) — widget lifecycle and message handlers.
  - `SessionController` (`src/ui/controllers/session_controller.py`) — session loading and chat timeline restoration.
  - `MemoryStatusController` (`src/ui/controllers/memory_status_controller.py`) — 3-second background polling for memory stats.
  - `MurmurController` (`src/ui/controllers/murmur_controller.py`) — ambient idle murmur display + optional TTS.
  - `STTController` (`src/ui/controllers/stt_controller.py`) — speech-to-text recording state machine and input bridging.
- **Widgets**: All custom widgets are located in `src/ui/widgets/`.
- **CSS**: Global styles are defined in `citrine.tcss`.

## 2. Key Bindings & The Footer

- **Global Bindings**: Application-level shortcuts are defined in the `BINDINGS` array of the `CitrineOS` class in `main.py`.
- **The Footer**: Textual's `Footer()` widget automatically displays these bindings at the bottom of the screen.
- **Binding Priorities & Visibility (CRITICAL)**: If a global binding shares a hotkey with a default widget binding (e.g., `ctrl+y`), Textual will shadow it. To prevent this, you **must** set `priority=True` in the `Binding` definition. Additionally, to ensure the shortcut physically renders in the Footer, you **must** set `show=True`.
  - *Example*: `Binding("ctrl+y", "copy_last", "Copy Last", priority=True, show=True)`

## 3. UI Threading & Asynchronous Updates

- **The Golden Rule**: The agent execution loop runs in a Textual `@work(thread=True)` worker thread, separate from the UI event loop. All UI mutations from the agent layer are routed through `UIBridgeMixin` which acts as a thin dispatch layer. It posts strongly-typed `Message` objects to the Textual event loop (handled by `MessageHandlersMixin`).
- **Implementation**: The agent layer calls methods on `self.ui_bridge` (like `stream_chunk()`). The bridge posts the corresponding message (e.g. `StreamChunk`) and returns immediately. Do not mutate widgets, reactives, or mount/remove widgets directly from the worker thread.
- **Async in Workers**: Textual's `@work(thread=True)` transparently bridges `await` expressions — the worker thread blocks while the coroutine runs on the event loop. All async tool dispatch, LLM streaming, and file I/O continue to work as expected.
- **Cancellation**: `worker.cancel()` sets a flag but does not interrupt the thread. The worker stops at the next `await` point. Long-running synchronous tool dispatch will not be interrupted mid-execution — this is the expected behavior.

## 4. Theme & Design System

- **Centralized Colors**: Avoid hardcoding hex colors in widgets. Use the centralized design tokens in `src/ui/theme.py`.
- **Rich Text**: When constructing `Rich` markup for labels or static text, import tokens directly from `theme.py` (e.g., `from src.ui import theme; f"[{theme.PRIMARY}]Hello[/{theme.PRIMARY}]"`).
- **Status & Phase**: Use `theme.status_color()` and `theme.phase_style()` for consistent status indicators and spinner colors across different widgets (like the `StatusBar` and `AgentStatePanel`).
- **Subdued Variants**: For borders, left-bar accents, and hover states, use the `*_DIM` color variants (e.g., `theme.ACCENT_DIM` for agent message borders, `theme.SUCCESS_DIM` for user message borders). Full-saturation colors are for text only.
- **Semantic Icons**: Use `theme.ICON_*` constants for consistent iconography (e.g., `ICON_SUCCESS`, `ICON_ERROR`, `ICON_TOOL`, `ICON_THINKING`). Do not hardcode emoji or symbols.
- **TCSS Variables**: The `citrine.tcss` file mirrors the theme tokens with `$c-*` CSS variables. When adding new CSS rules, always use these variables instead of hex values.
- **Overriding Default CSS**: Textual's built-in widgets (e.g., `Collapsible`, `RichLog`, `MarkdownFence`) ship with `DEFAULT_CSS` that uses built-in design variables (like `$surface`, `$background`, `$footer-background`). These default to neutral grays and will clash with the Tokyo Night palette. Always explicitly override `background`, `border`, and `background-tint` properties (especially on `:focus-within` or `:focus` states) to prevent gray colors from bleeding through.
- **Border-Induced Layout Shifts**: Borders in Textual consume physical terminal columns. If a widget dynamically gains a border (e.g., `border-left: thick $c-primary;`) on `:focus`, `:hover`, or via an active class, the content will noticeably shift sideways. To prevent text jitter, always define a transparent border of identical thickness on the base class (e.g., `border-left: thick transparent;`).
- **CSS Animations (CRITICAL)**: Do **NOT** use CSS `@keyframes` or `animation:` properties in `citrine.tcss`. Textual's TCSS parser does not fully support them and will crash on startup. For animations, either use CSS `transition:` in combination with Python-driven class toggling (e.g., `set_interval`), or use Textual's Python API natively inside `on_mount` (e.g., `self.styles.animate("opacity", 1.0, duration=0.8)`).

## 5. Streaming & Live Updates

- **Markdown Streams**: For agent messages that stream in, use the `append_chunk()` and `_flush()` pattern. Combine this with Textual's `set_interval` to debounce UI writes.
- **Memory Efficiency**: Never repeatedly concatenate large strings directly onto a reactive `content` property for massive streams, as this causes $O(n^2)$ memory bloat. Instead, accumulate chunks in a background buffer and flush them efficiently to a hidden property (like `_final_content`), re-rendering only when necessary.
- **Two Rendering Modes**: `AgentMessage` supports exactly two rendering modes:
  1. **Streaming mode** — created empty, fed chunks via `append_chunk()` during live generation, then sealed with `finalize_stream()`.
  2. **Pre-rendered mode** — created with full `content` upfront. The entire text is written to Markdown in one flush, with a CSS opacity fade-in (0 → 1 over 300ms) for a smooth entrance.
  Both modes produce visually identical final output.
- **No Fake Streaming**: The character-based `_run_fake_stream` has been removed. The `fake_stream_chunk_size` parameter no longer exists. Pre-rendered content renders instantly with a fade-in animation instead of dripping characters, which eliminates mid-tag rendering artifacts.
- **Finalization**: Always call a `finalize_stream()` method when the stream finishes to ensure the timer is stopped and any pending chunks are flushed to the screen asynchronously using `run_worker()`.

## 6. History Input & The "Prompt Bar"

- **Focus**: The `HistoryInput` (which extends `TextArea`) is generally the primary focus target.
- **State Changes**: When the agent is "Working", disable the input (`disabled = True`) and clear the placeholder. Re-enable it when idle.
- **Working Indicator**: A dedicated `#prompt-working-indicator` label inside the prompt bar shows "Working..." during agent execution. It is hidden by default (`display: none` in TCSS) and revealed by adding the `-working` CSS class to the `#prompt-bar` container. The prompt label dims to `$c-primary-dim` while the indicator is visible.
- **Class Toggling**: `on_history_input_submitted` adds `-working` to `#prompt-bar`; `_reenable_input` removes it.

## 7. WorkGroup (Collapsible Work Container)

- **Purpose**: Groups all intermediate work widgets (thinking blocks, tool terminals, system messages, directory trees) between a user prompt and the final agent response into a single collapsible section.
- **Location**: `src/ui/widgets/work_group.py`.
- **Lifecycle** (managed by `UIBridgeMixin` and `MessageHandlersMixin`, not the agent layer):
  1. `bridge.prepare_turn()` is called by the agent to signal a new turn. This internally dispatches a `PrepareTurn` message.
  2. All intermediate widgets are mounted inside the group via `_mount_to_work_group_or_timeline()` by the message handlers.
  3. `bridge.present_turn_response()` is called by the agent with the final content. This internally dispatches a `TurnResponse` message to collapse the group and mount the response.
  4. The agent never calls `begin_work_group` or `end_work_group` directly — these are private to the bridge (with public aliases only for crash recovery).
- **SoC Principle**: The agent emits *what happened* (prepare, present). The bridge decides *how* to render it (work groups, collapse, mount, scroll).
- **Tool Streaming**: To smooth visual transitions, when the LLM is generating a tool call, the raw JSON arguments are streamed directly into the WorkGroup visually. The stream handler (`streaming.py`) wraps these chunks in a Markdown ````json` code block so the user can watch the model construct the tool call before the `ToolTerminalWidget` executes it.
- **Click Isolation (CRITICAL)**: The `WorkGroup` uses a dedicated `_WorkGroupHeader(Horizontal)` sub-widget with `event.stop()` in its `on_click` handler. This prevents click events on child widgets (e.g., `ThinkingMessage` chevrons, `ToolTerminalWidget` collapsibles) from bubbling up and accidentally toggling the work group. **Never add a bare `on_click` to `WorkGroup` itself** — always route clicks through `_WorkGroupHeader`.
- **CSS Classes**: `work-group-header`, `work-group-chevron`, `work-group-summary`, `work-group-content`.
- **Initialization**: `_active_work_group` is initialized to `None` in `CitrineOS.__init__()` and reset on `/clear`.
- **Finalize Summary**: When finalized, the summary changes from "⧫ Working..." to "✓ Completed (N tools · Xs)" and the group collapses.

## 8. ToolTerminalWidget (Inline Terminal)

- **Purpose**: An expandable inline terminal pane for streaming tool execution output.
- **Location**: `src/ui/widgets/messages.py` (extends `Collapsible`).
- **Mounting**: Created by `ui.create_streaming_terminal()`, which routes through `_mount_to_work_group_or_timeline()` so it appears inside the active `WorkGroup`.
- **Streaming**: Output is piped via `ui.stream_to_terminal(tool_call_id, text)`.
- **Status Badges**: After tool execution, `bridge.print_tool_call()` calls `mark_success()` or `mark_error()` on the widget. This updates the collapsed title icon (⚙ → ✓ or ✗) and applies a CSS class (`tool-terminal-success` or `tool-terminal-error`) to color the `CollapsibleTitle`.
- **CSS Classes**: `ToolTerminalWidget`, `.inline-terminal`, `.tool-terminal-success`, `.tool-terminal-error`.

## 9. StatusBar

- **Purpose**: Inline status bar sitting above the prompt bar, showing real-time agent state.
- **Layout**: Horizontal row of `Label` widgets separated by `│` characters.
- **Components** (left to right):
  1. **Model pill** — model name with contrasting background (`status-model-pill` class).
  2. **State indicator** — animated spinner during execution, `● Idle` when idle. Uses `phase_style()` for color.
  3. **Turn counter** — `T01`, `T02`, etc. Driven by the `turn_display` reactive property, synced from `main.py._sync_turn_count()`.
  4. **Context gauge** — bar chart of context window usage percentage.
  5. **TPS** — tokens per second during streaming.
- **Spinner**: Animated at 12 FPS via `set_interval`. Timer is started/stopped by the `watch_state` reactive watcher.

## 10. Agent State Panel

- **Purpose**: Right sidebar showing live agent state (turn, skill, memory status, tool budget, recent tools).
- **Section Headers**: Each section uses a theme-colored icon prefix for visual hierarchy:
  - `◆ AGENT` (primary/amber) — turn number, active skill
  - `◇ CONTEXT` (accent/blue) — memory and user file line counts with status icons
  - `⚙ TOOLS` (warning/yellow) — budget progress bar, recent tool calls
- **Tool Budget Bar**: A `ProgressBar` widget that color-codes based on usage ratio: green (< 60%), yellow (60–85%), red (> 85%). CSS classes `budget-healthy`, `budget-warning`, `budget-critical` are toggled dynamically.
- **Memory Status**: Polled every 3 seconds from a background thread. Shows line counts for `MEMORY.md` and `USER.md`, with a "✓" icon when populated and "○" when empty. Uses mtime-based change detection to skip redundant file reads.

## 11. Session Panel

- **Purpose**: Left sidebar showing session history with the ability to switch sessions.
- **Active Session**: The currently active session is highlighted with a `▸` marker, `session-item-active` CSS class, and amber-colored timestamp.
- **Relative Timestamps**: Session dates are shown as relative times (e.g., "2h ago", "3d ago") for quick scanning.
- **Click Handling**: Uses a walk-up-the-tree approach (`while target is not None`) to find the `SessionItem` ancestor, fixing fragile `event.widget` checks with nested markup labels.
- **Hover Affordance**: `.session-item:hover` adds a left-border accent (`$c-accent-dim`) to signal interactivity. The active session's hover preserves the primary border.
- **Smart Refresh**: `load_sessions()` tracks `_last_session_ids` and compares against the current filesystem state. It skips the full `remove_children()` + remount cycle when nothing has changed, preventing visible flicker. The `_needs_active_update()` helper detects when only the active marker changed.
- **Deferred Session Creation**: Session folders are **not** created on app startup. The folder is lazily materialized in `on_history_input_submitted` (via `scribe.session_dir.mkdir()`) immediately before `load_sessions()` is called, so the sidebar shows the new session on the first prompt.

## 12. Turn Counter Semantics

- **Definition**: The turn counter (`turn_count` in `CitrineOS`) represents which user prompt is currently active.
- **Increment Timing**: The counter increments at the start of `on_history_input_submitted` — but only for turns 2+. The guard `if self.chat_history:` ensures the first prompt stays at T01.
- **Why not after agent response?**: Incrementing after `execute_turn()` would cause T02 to appear immediately after the first agent response, before the user has sent a second prompt. This is misleading.
- **Sync**: `_sync_turn_count()` pushes the value to both `AgentStatePanel.turn_count` and `StatusBar.turn_display`.

## 13. Timeline Widget Hierarchy

The `#chat-timeline` (`VerticalScroll`) contains widgets in this order for each turn:

```text
TurnHeader (Rule + turn label)
UserMessage
WorkGroup (collapsible)
├── _WorkGroupHeader (chevron + summary)
└── _content (Vertical)
    ├── ThinkingMessage (collapsible)
    ├── AgentMessage (tool call JSON streaming blocks)
    ├── ToolTerminalWidget (collapsible, with status badge)
    ├── AgentMessage (intermediate narration)
    ├── SystemMessage
    ├── Static (directory trees)
    └── ... (more tools/thinking per iteration)
AgentMessage (final response, mounted via mount_agent_response)
```

- **Inside the WorkGroup**: All streaming panels (`thinking` and intermediate `agent` text), tool terminals, system messages, and directory trees are mounted inside the active `WorkGroup` via `_mount_to_work_group_or_timeline()` in the message handlers.
- **Outside the WorkGroup**: The final agent response is mounted directly on the timeline after the bridge dispatches `TurnResponse`. The UI creates a pre-rendered `AgentMessage` (with CSS fade-in) to avoid flash-then-restream artifacts.
- **Error Recovery**: If the agent loop throws an exception, `end_work_group()` is called in the exception handler (via the backward-compatible public alias) to dispatch `EndWorkGroup` and prevent a dangling open work group.

## 14. Interactive Next Steps

- **Purpose**: The agent can optionally provide clickable "Next Steps" buttons at the end of its final response to guide the user's workflow.
- **Generation**: Extracted from the `next_steps` array inside the `final_answer` tool payload.
- **Rendering**: Rendered as a `Vertical` stack of `Button` widgets under the `AgentMessage` markdown content.
- **Styling**: Styled in `citrine.tcss` (`.next-step-button`) to match the Tokyo Night aesthetic, appearing as subtle list items (`$c-border-subtle`) that elevate and illuminate (`$c-primary` border) on hover and focus.
- **Interaction**: Clicks are intercepted in `CitrineOS.on_button_pressed()` where the button label is injected into the `HistoryInput` and immediately submitted on behalf of the user.
- **State Persistence (Sticky Menu)**: The UI maintains a `_pending_next_steps` list in the background. If the user clicks a button, it is removed from the pending list and all old containers are wiped from the timeline. If the agent does not provide new `next_steps` on a subsequent turn, the UI Bridge carries the remaining pending steps forward, rendering them at the bottom of the new turn while surgically removing old `.next-steps-container` widgets from previous messages. This creates a floating menu that follows the user down the timeline.
