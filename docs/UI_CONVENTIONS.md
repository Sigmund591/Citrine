# Citrine UI Conventions

> Comprehensive guide to Citrine's Textual TUI architecture, widget hierarchy, threading boundaries, design system, and live interaction patterns.

## 1. Framework & Core Architecture

- **Framework**: Citrine uses Textual for its terminal user interface.
- **Entry Point**: [`main.py`](main.py) is the orchestrator and defines the root `App` subclass (`CitrineOS`).
- **Command Palette Integration**: Integrates [`SlashCommandProvider`](src/ui/command_provider.py) into Textual's built-in command palette (`ctrl+p`), uniting native Textual system commands with Citrine `/commands`.
- **Mixins & Controllers**: `CitrineOS` maintains a clean separation of concerns between UI routing and domain controllers:
  - [`UIBridgeMixin`](src/ui/bridge.py) — Thread-safe message dispatcher routing agent actions from worker threads to the Textual event loop.
  - [`MessageHandlersMixin`](src/ui/mixins/message_handlers_mixin.py) — Event loop message handlers managing widget lifecycles, streaming panels, and throttled scrolling.
  - [`SessionController`](src/ui/controllers/session_controller.py) — Session switching, disk loading, and visual timeline reconstruction.
  - [`MemoryStatusController`](src/ui/controllers/memory_status_controller.py) — 3-second background polling for `MEMORY.md` and `USER.md` line statistics.
  - [`MurmurController`](src/ui/controllers/murmur_controller.py) — Ambient idle murmur display and optional speech synthesis.
  - [`STTController`](src/ui/controllers/stt_controller.py) — Speech-to-text recording state machine, animated pulsing button, and transcript injection.
- **Widgets**: All custom widgets reside under [`src/ui/widgets/`](src/ui/widgets/).
- **CSS**: Stylesheets are centralized in `citrine.tcss`.
- **Markdown Pre-Warming**: `main.py` launches a background worker thread (`_prewarm_markdown()`) on mount to pre-load `markdown_it` and `pygments` lexers (Python, Bash, JSON, Markdown, YAML, etc.), preventing first-turn UI lag during streaming.

## 2. Key Bindings & The Footer

Application-level shortcuts are declared in the `BINDINGS` list on `CitrineOS` in [`main.py`](main.py):

| Shortcut | Action | Description | Options |
| --- | --- | --- | --- |
| `ctrl+c` | `quit` | Exit the application | Default |
| `ctrl+l` | `clear_chat` | Clear active chat timeline | Default |
| `ctrl+h` | `home` | Reset workspace / return to home view | `show=True` |
| `escape` | `abort` | Abort runaway or expensive agent turn | `show=True` (Safety Critical) |
| `ctrl+b` | `toggle_sidebar` | Toggle left session sidebar visibility | Default |
| `ctrl+y` | `copy_last` | Copy last agent response to clipboard | `priority=True, show=True` |
| `ctrl+r` | `read_last` | Read last agent response aloud via TTS | `priority=True, show=True` |
| `pageup` | `scroll_up` | Scroll timeline up one page | `show=True` |
| `pagedown` | `scroll_down` | Scroll timeline down one page | `show=True` |
| `end` | `jump_to_bottom` | Jump to latest message in timeline | `show=True` |

> [!IMPORTANT]
> **Binding Priorities & Visibility:**
> If a global binding shares a hotkey with a child widget's default binding (e.g., `ctrl+y` or `ctrl+r` within Textual's `TextArea`), the child widget will shadow and swallow the event. To guarantee execution at the application level, you **must** specify `priority=True`. To guarantee rendering in Textual's `Footer()`, you **must** explicitly set `show=True`.

## 3. UI Threading & Asynchronous Updates

Textual enforces strict event-loop thread discipline. Citrine bridges worker threads and the UI through two deterministic patterns:

1. **Agent Worker Thread to UI (Message-Passing Dispatch):**
   - The agent execution loop runs inside a `@work(thread=True)` real OS thread.
   - All UI mutations are initiated through [`UIBridgeMixin`](src/ui/bridge.py), which converts semantic calls (`stream_begin`, `stream_chunk`, `prepare_turn`, `present_turn_response`, `create_streaming_terminal`, etc.) into strongly-typed `Message` subclasses defined in [`src/ui/messages.py`](src/ui/messages.py).
   - The bridge invokes `self.post_message(msg)`. Because Textual's `post_message` is inherently thread-safe, execution returns immediately without blocking worker threads.
   - Message handlers in [`MessageHandlersMixin`](src/ui/mixins/message_handlers_mixin.py) execute sequentially on the main event loop thread, ensuring race-free widget creation, mounting, and mutations.

2. **Controller Worker Threads to UI (Thread-Marshaled Callbacks):**
   - When non-message controller workers need to mutate UI widgets directly (e.g., [`MemoryStatusController`](src/ui/controllers/memory_status_controller.py) pushing line counts or [`STTController`](src/ui/controllers/stt_controller.py) injecting transcribed text), they marshal calls through `self.app.call_from_thread(callback, *args)`.

> [!CAUTION]
> **Worker Thread Discipline:** Never mutate widgets, modify reactive properties, or mount/remove DOM nodes directly from worker threads. Always dispatch via `self.post_message()` or marshal via `self.app.call_from_thread()`.

## 4. Theme & Design System

Citrine employs a centralized multi-theme design system with tokens declared in [`src/ui/theme.py`](src/ui/theme.py), supporting **11 total themes** organized into two collections:

- **Alchemical Magnum Opus Collection:**
  - `rubedo`: Deep garnet wine canvas (`#18080d`), panel `#240c14`, crimson primary `#ff385c`, gold accent `#f5a623`.
  - `albedo`: Luminous pearl/alabaster light theme canvas (`#f0f2f7`), panel `#ffffff`, sapphire primary `#2563eb`, jade accent `#059669`.
  - `nigredo`: Abyssal OLED void black canvas (`#060608`), panel `#0f0f14`, electric violet primary `#9d72ff`, cyan accent `#38bdf8`.
  - `emerald-tablet`: Mystical malachite green canvas (`#06180e`), panel `#0c2617`, neon emerald primary `#00f59b`, gold accent `#fbbf24`.
- **Developer Classics Collection:**
  - `tokyo-night` *(Default)*: Neon-noir twilight canvas (`#13111c`), panel `#1a1626`, amber primary `#e0af68`, cyan accent `#7aa2f7`.
  - `catppuccin-mocha`: Cozy mocha slate canvas (`#1e1e2e`), panel `#252538`, mauve primary `#cba6f7`, blue accent `#89b4fa`.
  - `nord`: Polar Night arctic slate canvas (`#242933`), panel `#2e3440`, frost cyan primary `#88c0d0`, blue accent `#81a1c1`.
  - `dracula`: Vampiric purple-slate canvas (`#1e1f29`), panel `#282a36`, neon pink primary `#ff79c6`, purple accent `#bd93f9`.
  - `gruvbox-dark`: Warm sepia-charcoal canvas (`#1d2021`), panel `#282828`, bright orange primary `#fe8019`, aqua accent `#8ec07c`.
  - `rose-pine`: Soho dark pine canvas (`#191724`), panel `#1f1d2e`, rose gold primary `#ebbcba`, iris accent `#c4a7e7`.
  - `one-dark-pro`: Balanced slate canvas (`#21252b`), panel `#282c34`, cyan primary `#61afef`, purple accent `#c678dd`.

- **Contrast-Compliant Palettes:** Text colors and dim tokens are calibrated across all palettes to achieve WCAG AA contrast standards (>= 4.5:1 ratio) against their respective backgrounds in both dark and light modes.
- **Centralized Semantic Tokens:** Widgets import semantic roles directly from `theme.py` (`PRIMARY`, `PRIMARY_DIM`, `ACCENT`, `ACCENT_DIM`, `SUCCESS`, `SUCCESS_DIM`, `WARNING`, `DANGER`, `THINKING`, `FOCUS`, `BG`, `PANEL`, `ELEVATED`, `TEXT`, `TEXT_DIM`).
- **Catalog & Palette Access:** `THEMES` dictionary maps theme names to full token dictionaries. `get_theme_palette(name)` provides safe retrieval with fallback to `DEFAULT_THEME` (`"tokyo-night"`).
- **Semantic Icons:** Consistent iconography is enforced via `theme.ICON_*` constants (`ICON_SUCCESS = "✓"`, `ICON_ERROR = "✗"`, `ICON_TOOL = "⚙"`, `ICON_THINKING = "◐"`, `ICON_WORK = "⧫"`, `ICON_STREAMING = "▸"`, `ICON_IDLE = "●"`). Hardcoding raw emoji is prohibited.
- **Dynamic Helper Functions:**
  - `theme.status_color(ratio)`: Returns `SUCCESS` (< 60%), `WARNING` (60–85%), or `DANGER` (> 85%) for budget gauges and context usage.
  - `theme.phase_style(phase)`: Maps status strings to corresponding `(color_hex, icon)` tuples for status bar indicators.
- **TCSS Variables:** `citrine.tcss` mirrors theme tokens using `$c-*` variables (`$c-bg`, `$c-primary`, `$c-border-subtle`).
- **Layout Shift Prevention:** In Textual, adding borders dynamically shifts layout columns. Base classes must declare an identical transparent border (e.g., `border-left: thick transparent;`) so that focus or hover states (`border-left: thick $c-primary;`) do not cause text jitter.
- **CSS Animation Restriction:** Textual's TCSS parser does **not** support `@keyframes` or `animation:` properties. For animations, use CSS `transition:` with class toggling, or use Textual's Python animation API (`self.styles.animate("opacity", 1.0, duration=0.3)`).

## 5. Streaming & Live Updates

### `AgentMessage` Dual Rendering Modes

The [`AgentMessage`](src/ui/widgets/messages.py#L48) widget supports two rendering modes:

1. **Live Streaming Mode:**
   - Created empty when generation starts.
   - Chunks are appended via `append_chunk()` and scheduled onto `Markdown.get_stream()` using `call_later`.
   - Finalized via `finalize_stream()`, which safely stops the stream writer.

2. **Pre-Rendered Mode:**
   - Created with complete `content` upfront (e.g. final responses, session restoration).
   - Paragraph-chunked writing: Splits content on double-newlines (`\n\n`) and yields execution between paragraphs via `await asyncio.sleep(0)`. This prevents event loop starvation during large markdown parses.
   - Opacity fade-in animation (`self.styles.animate("opacity", 1.0, duration=0.3)`) ensures smooth entrance without restreaming artifacts.

> [!NOTE]
> Character-by-character fake streaming and `fake_stream_chunk_size` have been completely eliminated. Pre-rendered content displays instantly with fade-in animation, preventing broken markdown tags.

### `ThinkingMessage` Debounced Reasoning

The [`ThinkingMessage`](src/ui/widgets/messages.py#L163) widget renders reasoning traces:

- **Debounced Flush:** Chunks are buffered in memory and flushed to the screen every 100ms (`_FLUSH_MS = 100`) via a timer, avoiding per-token re-render overhead.
- **Active Reasoning Indicator:** Displays a live trailing block cursor (`▊`) during generation.
- **Collapse on Finalize:** Upon completion, the timer stops, the cursor is removed, the panel auto-collapses (`expanded = False`), and header metadata is updated with character count and elapsed seconds (e.g., `(2,410 chars · 3.2s)`).
- **Interactive Expansion:** Can be toggled at any time by clicking the header or pressing `Enter` / `Space` when focused.

## 6. History Input & The Prompt Bar

- **Widget Architecture:** [`HistoryInput`](src/ui/widgets/history_input.py) extends `TextArea`:
  - Persistent history navigation using Up/Down arrow keys backed by `~/.citrine_prompt_history`.
  - Multiline input using `Shift+Enter` (inserts a newline without submitting).
- **Execution State:** When the agent begins working, `HistoryInput` is disabled (`disabled = True`).
- **Working Indicator:** The `#prompt-bar` container receives the `-working` CSS class, revealing the `#prompt-working-indicator` label ("Working...") and dimming the prompt symbol (`#prompt-label`) to `$c-primary-dim`.
- **Speech-to-Text Button (`#stt-toggle`):**
  - Managed by [`STTController`](src/ui/controllers/stt_controller.py).
  - Toggles between idle `🎙️` and recording `🛑` with variant `error`.
  - Runs a 0.75-second interval timer pulsing the `.stt-recording-pulse` CSS class during active recording.
  - Pushes recognized text into `HistoryInput` via `call_from_thread` and moves the cursor to the end.

## 7. WorkGroup (Collapsible Work Container)

Intermediate reasoning and tool execution are encapsulated inside a collapsible [`WorkGroup`](src/ui/widgets/work_group.py) container:

- **Lifecycle:**
  1. `bridge.prepare_turn(turn_number)` dispatches `PrepareTurn`, mounting a new `WorkGroup`.
  2. Intermediate widgets (`ThinkingMessage`, tool streaming blocks, `ToolTerminalWidget`, `SystemMessage`, directory trees) are mounted inside `WorkGroup._content`.
  3. `bridge.present_turn_response(content)` dispatches `TurnResponse`:
     - Invokes `wg.strip_agent_messages(content)` to remove the duplicate final agent response from inside the group while preserving intermediate tool-call JSON blocks.
     - Invokes `wg.finalize()`, updating the summary to `✓ Completed (N tools · Xs)` and collapsing the container.
     - Mounts the pre-rendered final `AgentMessage` directly on `#chat-timeline`.
- **Click Isolation (CRITICAL):** Clicks on the header row are intercepted by `_WorkGroupHeader` with `event.stop()`. This prevents clicks on child widgets (e.g. collapsing a `ToolTerminalWidget` or toggling a `ThinkingMessage`) from bubbling up and accidentally toggling the entire `WorkGroup`.
- **Crash Recovery:** If an unhandled exception occurs in the agent loop, `bridge.end_work_group()` is called in the exception handler to close and collapse any open work group.

## 8. ToolTerminalWidget (Inline Terminal)

Inline command execution and streaming stdout are rendered via [`ToolTerminalWidget`](src/ui/widgets/messages.py#L287):

- **Structure:** Extends `Collapsible`, wrapping a `RichLog(max_lines=500, highlight=True, auto_scroll=True)`.
- **Mounting:** Created by `bridge.create_streaming_terminal()` and mounted directly inside the active `WorkGroup`.
- **Live Output Streaming:** Streamed stdout lines are written via `bridge.stream_to_terminal(tool_call_id, text)`.
- **Status Badges:** Upon tool completion, `bridge.print_tool_call()` calls `mark_success()` or `mark_error()`. This updates the collapsed header icon (`⚙` → `✓` or `✗`) and applies `.tool-terminal-success` or `.tool-terminal-error` to color the title.

## 9. StatusBar

The [`StatusBar`](src/ui/widgets/status_bar.py) sits immediately above the prompt bar, displaying real-time agent metrics:

- **Model Pill:** Displays the active model name with a high-contrast background pill (`.status-model-pill`).
- **State Indicator & Spinner:** Displays `● Idle` when idle. When active, animates a 12 FPS braille spinner driven by `watch_state` with color styled via `theme.phase_style()`.
- **Turn Counter:** Displays `T01`, `T02`, etc., driven reactively from `turn_display`.
- **Context Gauge:** Displays context window usage percentage with gradient coloring via `theme.status_color()`.
- **TPS Counter:** Displays tokens-per-second throughput during LLM generation.

## 10. Agent State Panel

The [`AgentStatePanel`](src/ui/widgets/agent_panel.py) forms the right sidebar:

- **Visibility:** Intentionally hidden on startup (`display = False`) and revealed when the user submits their first prompt.
- **Section Structure:**
  - `◆ AGENT`: Turn number and active skill badge.
  - `◇ CONTEXT`: Line counts for `MEMORY.md` and `USER.md` with visual status indicators.
  - `⚙ TOOLS`: Dynamic tool budget progress bar (`budget-healthy`, `budget-warning`, `budget-critical`) and a scrolling queue of recent tool executions.
- **Filesystem Polling:** [`MemoryStatusController`](src/ui/controllers/memory_status_controller.py) polls memory files every 3 seconds from a background worker thread, using `mtime` checks to skip redundant reads and pushing updates via `call_from_thread`.

## 11. Session Panel & Timeline Reconstruction

The [`SessionPanel`](src/ui/widgets/session_panel.py) forms the left sidebar:

- **Active Session Highlighting:** The active session displays a `▸` marker, `.session-item-active` class, and amber timestamp.
- **Relative Timestamps:** Sessions show formatted relative ages (e.g. `10m ago`, `3d ago`).
- **Smart Refresh:** Compares session ID lists on disk; skips DOM re-mounting if the list has not changed.
- **Timeline Reconstruction:** When a session is selected, [`SessionController.load_session()`](src/ui/controllers/session_controller.py#L23) reads the latest `chat_history.json` via `SessionLog.from_disk()`, mounts historical `TurnHeader`, `UserMessage`, `AgentMessage`, and `SystemMessage` widgets without re-executing tools, and jumps to the bottom.

## 12. Turn Counter Semantics

- **Active Turn Definition:** `turn_count` in `CitrineOS` represents the active user interaction cycle.
- **Increment Timing:** Increments at the start of `on_history_input_submitted` for turns $\ge 2$. Guarded by `if self.chat_history:` so the initial prompt remains `T01`.
- **Rationale:** Incrementing after turn execution would prematurely display `T02` before the user has submitted their second prompt.
- **Synchronization:** `_sync_turn_count()` synchronizes the count across `AgentStatePanel` and `StatusBar`.

## 13. Timeline Widget Hierarchy

The `#chat-timeline` (`VerticalScroll`) contains widgets in strict chronological order:

```text
TurnHeader (Rule + turn label + timestamp)
UserMessage
WorkGroup (collapsible container)
├── _WorkGroupHeader (chevron + summary + click isolation)
└── _content (Vertical)
    ├── ThinkingMessage (collapsible reasoning block)
    ├── AgentMessage (tool call JSON streaming blocks)
    ├── ToolTerminalWidget (inline collapsible stdout terminal)
    ├── AgentMessage (intermediate narration)
    ├── SystemMessage
    └── Static (directory trees)
AgentMessage (pre-rendered final response with fade-in)
└── [Optional] Vertical (.next-steps-container with .next-step-button items)
```

## 14. Interactive Next Steps (Sticky Floating Menu)

- **Source:** Extracted from the `next_steps: list[str]` argument of `final_answer`.
- **Rendering:** Mounted inside `.next-steps-container` as a vertical stack of `.next-step-button` widgets directly beneath the final response.
- **Interaction:** Clicking a button injects its text into `HistoryInput` and auto-submits on the user's behalf.
- **Sticky Menu Behavior:**
  - Old `.next-steps-container` widgets are removed from prior messages upon new turn submission or button press.
  - If a subsequent turn provides no new `next_steps`, the UI Bridge carries forward the remaining pending steps, mounting them at the bottom of the new turn.

## 15. Boot Dashboard & Initial View

On application launch before any prompts are submitted:

- [`DashboardWidget`](src/ui/widgets/banner.py) mounts on `#chat-timeline`.
- Displays ASCII banner art, active model configuration, workspace root, pending session ID, and keyboard shortcuts table.
- Cleared automatically on the user's first prompt submission.

## 16. Throttled Scrolling & Viewport Discipline

All timeline scrolling is centralized in `MessageHandlersMixin._throttled_scroll(force: bool)`:

- **Monotonic Rate-Limiting:** Debounced to 250ms during rapid stream chunk appending to eliminate UI stutter and CPU churn.
- **Force Overrides:** Major lifecycle events (stream begin, terminal output, final turn response) pass `force=True` to immediately scroll to the bottom.
- **User Scroll-Up Protection:** If the user scrolls up (`_user_scrolled_up = True`), non-forced automated scrolling is suppressed so reading is never interrupted.
