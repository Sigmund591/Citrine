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
