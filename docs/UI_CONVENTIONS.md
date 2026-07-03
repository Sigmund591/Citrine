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
- **Binding Priorities (CRITICAL)**: If a global binding shares a hotkey with a default widget binding (e.g., `TextArea` uses `ctrl+y` for Redo), Textual will shadow the global binding when that widget is focused, removing it from the Footer. To prevent this and force the global binding to display and function at all times, you **must** set `priority=True` in the `Binding` definition.
  - *Example*: `Binding("ctrl+y", "copy_last", "Copy Last", priority=True)`

## 3. UI Threading & Asynchronous Updates

- **The Golden Rule**: The main loop is an async `textual` loop. Any UI modifications (e.g., updating labels, changing widget state) originating from a background thread (like the agent execution thread) **MUST** be routed through the UI thread.
- **Implementation**: Use the `UIBridgeMixin` provided in `src/ui/bridge.py`. Call `self.ui_bridge._invoke(func, *args, **kwargs)` to safely queue updates. Do not mutate UI components directly from background threads.

## 4. Theme & Styling Tokens

- **Centralized Colors**: Avoid hardcoding hex colors in widgets. Use the centralized design tokens in `src/ui/theme.py`.
- **Rich Text**: When constructing `Rich` markup for labels or static text, import tokens directly from `theme.py` (e.g., `from src.ui import theme; f"[{theme.PRIMARY}]Hello[/{theme.PRIMARY}]"`).
- **Status & Phase**: Use `theme.status_color()` and `theme.phase_style()` for consistent status indicators and spinner colors across different widgets (like the `StatusBar` and `AgentStatePanel`).

## 5. Streaming & Live Updates

- **Markdown Streams**: For agent messages that stream in, use the `append_chunk()` and `_flush()` pattern seen in `AgentMessage` and `ThinkingMessage` (in `messages.py`) combined with Textual's `set_interval` to debounce UI writes.
- **Finalization**: Always call a `finalize_stream()` method when the stream finishes to ensure the timer is stopped and any pending chunks are flushed to the screen.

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

## 8. ToolTerminalWidget (Inline Terminal)

- **Purpose**: An expandable inline terminal pane for streaming tool execution output.
- **Location**: `src/ui/widgets/messages.py` (extends `Collapsible`).
- **Mounting**: Created by `ui.create_streaming_terminal()`, which routes through `_mount_to_work_group_or_timeline()` so it appears inside the active `WorkGroup`.
- **Streaming**: Output is piped via `ui.stream_to_terminal(tool_call_id, text)`.
- **CSS Classes**: `ToolTerminalWidget`, `.inline-terminal`.

## 9. Timeline Widget Hierarchy

The `#chat-timeline` (`VerticalScroll`) contains widgets in this order for each turn:

```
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
