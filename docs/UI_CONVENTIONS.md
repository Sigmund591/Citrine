# Citrine UI Conventions

This document captures the current User Interface (UI) conventions and patterns used in the Citrine TUI. It serves as a reference for agents and developers modifying or extending the interface.

## 1. Framework & Core Architecture

- **Framework**: Citrine uses the `textual` framework for Python.
- **Entry Point**: `main.py` is the orchestrator and defines the root `App` subclass (`CitrineOS`).
- **Widgets**: All custom widgets are located in `src/ui/widgets/`.
- **CSS**: Global styles are defined in `citrine.tcss`.

## 2. Key Bindings & The Footer

- **Global Bindings**: Application-level shortcuts are defined in the `BINDINGS` array of the `CitrineOS` class in `main.py`.
- **The Footer**: Textual's `Footer()` widget automatically displays these bindings at the bottom of the screen.
- **Binding Priorities & Visibility (CRITICAL)**: If a global binding shares a hotkey with a default widget binding (e.g., `ctrl+y`), Textual will shadow it. To prevent this, you **must** set `priority=True` in the `Binding` definition. Additionally, to ensure the shortcut physically renders in the Footer, you **must** set `show=True`.
  - *Example*: `Binding("ctrl+y", "copy_last", "Copy Last", priority=True, show=True)`

## 3. UI Threading & Asynchronous Updates

- **The Golden Rule**: The main loop is an async `textual` loop. Any UI modifications (e.g., updating labels, changing widget state) originating from a background thread (like the agent execution thread) **MUST** be routed through the UI thread.
- **Implementation**: Use the `UIBridgeMixin` provided in `src/ui/bridge.py`. Call `self.ui_bridge._invoke(func, *args, **kwargs)` to safely queue updates. Do not mutate UI components directly from background threads.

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
- **Finalization**: Always call a `finalize_stream()` method when the stream finishes to ensure the timer is stopped and any pending chunks are flushed to the screen asynchronously using `run_worker()`.

## 6. History Input & The "Prompt Bar"

- **Focus**: The `HistoryInput` (which extends `TextArea`) is generally the primary focus target.
- **State Changes**: When the agent is "Working", disable the input (`disabled = True`) and update the placeholder to clearly indicate the system is busy. Re-enable it when idle.

## 7. WorkGroup (Collapsible Work Container)

- **Purpose**: Groups all intermediate work widgets (thinking blocks, tool terminals, system messages, directory trees) between a user prompt and the final agent response into a single collapsible section.
- **Location**: `src/ui/widgets/work_group.py`.
- **Lifecycle**:
  1. `ui.begin_work_group()` is called at the start of each ReAct loop iteration (in `agent_loop.py`).
  2. All intermediate widgets are mounted inside the group via `ui._mount_to_work_group_or_timeline()`.
  3. `ui.end_work_group()` is called before the final response, collapsing the group.
  4. The final response is mounted directly on the timeline via `ui.mount_agent_response()`.
- **Click Isolation (CRITICAL)**: The `WorkGroup` uses a dedicated `_WorkGroupHeader(Horizontal)` sub-widget with `event.stop()` in its `on_click` handler. This prevents click events on child widgets (e.g., `ThinkingMessage` chevrons, `ToolTerminalWidget` collapsibles) from bubbling up and accidentally toggling the work group. **Never add a bare `on_click` to `WorkGroup` itself** — always route clicks through `_WorkGroupHeader`.
- **CSS Classes**: `work-group-header`, `work-group-chevron`, `work-group-summary`, `work-group-content`.
- **Initialization**: `_active_work_group` is initialized to `None` in `CitrineOS.__init__()` and reset on `/clear`.
- **Finalize Summary**: When finalized, the summary changes from "⧫ Working..." to "✓ Completed (N tools · Xs)" and the group collapses.

## 8. ToolTerminalWidget (Inline Terminal)

- **Purpose**: An expandable inline terminal pane for streaming tool execution output.
- **Location**: `src/ui/widgets/messages.py` (extends `Collapsible`).
- **Mounting**: Created by `ui.create_streaming_terminal()`, which routes through `_mount_to_work_group_or_timeline()` so it appears inside the active `WorkGroup`.
- **Streaming**: Output is piped via `ui.stream_to_terminal(tool_call_id, text)`.
- **CSS Classes**: `ToolTerminalWidget`, `.inline-terminal`.

## 9. Agent State Panel

- **Purpose**: Right sidebar showing live agent state (turn, skill, memory status, tool budget, recent tools).
- **Tool Budget Bar**: A `ProgressBar` widget that color-codes based on usage ratio: green (< 60%), yellow (60–85%), red (> 85%).
- **Memory Status**: Polled every 3 seconds from a background thread. Shows line counts for `MEMORY.md` and `USER.md`, with a "✓" icon when populated and "○" when empty.

## 10. Session Panel

- **Purpose**: Left sidebar showing session history with the ability to switch sessions.
- **Active Session**: The currently active session is highlighted with a `▸` marker and amber-colored timestamp.
- **Relative Timestamps**: Session dates are shown as relative times (e.g., "2h ago", "3d ago") for quick scanning.
- **Click Handling**: Uses a walk-up-the-tree approach (`while target is not None`) to find the `SessionItem` ancestor, fixing fragile `event.widget` checks with nested markup labels.

## 11. Timeline Widget Hierarchy

The `#chat-timeline` (`VerticalScroll`) contains widgets in this order for each turn:

```text
TurnHeader
UserMessage
WorkGroup (collapsible)
├── _WorkGroupHeader (chevron + summary)
└── _content (Vertical)
    ├── ThinkingMessage (collapsible)
    ├── ToolTerminalWidget (collapsible)
    ├── AgentMessage (intermediate narration)
    ├── SystemMessage
    ├── Static (directory trees)
    └── ... (more tools/thinking per iteration)
AgentMessage (final response, mounted via mount_agent_response)
```

- **Inside the WorkGroup**: All streaming panels (`thinking` and intermediate `agent` text), tool terminals, system messages, and directory trees are mounted inside the active `WorkGroup` via `_mount_to_work_group_or_timeline()`.
- **Outside the WorkGroup**: The final agent response is mounted directly on the timeline after `end_work_group()` is called. The `mount_agent_response()` bridge method creates a pre-rendered `AgentMessage` (no streaming animation) to avoid flash-then-restream artifacts.
- **Error Recovery**: If the agent loop throws an exception, `end_work_group()` is called in the exception handler to prevent a dangling open work group.

## 12. Interactive Next Steps

- **Purpose**: The agent can optionally provide clickable "Next Steps" buttons at the end of its final response to guide the user's workflow.
- **Generation**: Extracted from the `next_steps` array inside the `final_response` tool payload.
- **Rendering**: Rendered as a `Vertical` stack of `Button` widgets under the `AgentMessage` markdown content.
- **Styling**: Styled in `citrine.tcss` (`.next-step-button`) to match the Tokyo Night aesthetic, appearing as subtle list items (`$c-border-subtle`) that elevate and illuminate (`$c-primary` border) on hover and focus.
- **Interaction**: Clicks are intercepted in `CitrineOS.on_button_pressed()` where the button label is injected into the `HistoryInput` and immediately submitted on behalf of the user.
- **State Persistence (Sticky Menu)**: The UI maintains a `_pending_next_steps` list in the background. If the user clicks a button, it is removed from the pending list and all old containers are wiped from the timeline. If the agent does not provide new `next_steps` on a subsequent turn, the UI Bridge carries the remaining pending steps forward, rendering them at the bottom of the new turn while surgically removing old `.next-steps-container` widgets from previous messages. This creates a floating menu that follows the user down the timeline.
