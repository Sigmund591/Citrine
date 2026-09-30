# UI Conventions

Architecture and design guidelines for Citrine's Textual Terminal User Interface (TUI).

## Framework & Core Architecture

Citrine's terminal interface runs on [Textual](https://textual.textualize.io/). The system cleanly separates widget rendering from operational controller logic.

```text
src/tui/
├── bridge.py                   ← Textual implementation of AgentUIBridge
├── command_provider.py         ← Command Palette integration
├── theme.py                    ← WCAG AA color palettes and icon tokens
├── controllers/
│   ├── bootstrap_controller.py ← Eager workspace setup, scribe wiring, highlighter prewarming
│   ├── command_controller.py   ← Slash-command registry, fuzzy matching, and dispatch
│   ├── memory_status_controller.py ← Dynamic memory badge updates
│   ├── murmur_controller.py    ← Idle timers and ambient background thoughts
│   ├── session_controller.py   ← Session loading, switching, creation, and rollback
│   └── stt_controller.py       ← SSOT for voice recording state and mic animations
└── widgets/
    ├── agent_panel.py          ← Right sidebar (tool budget, active memory files)
    ├── banner.py               ← ASCII hero banner with dynamic terminal width scaling
    ├── history_input.py        ← Prompt input with command history navigation
    ├── messages.py             ← UserMessage, AgentMessage, and ThinkingMessage
    ├── session_panel.py        ← Left sidebar for past session navigation
    ├── slash_hints.py          ← Autocomplete popup for slash commands
    ├── status_bar.py           ← Model indicator, spinner, context bar, and TPS telemetry
    └── work_group.py           ← Collapsible container for turn reasoning and tool runs
```

---

## Controllers as Domain Authorities

To keep `main.py` lean, domain logic is partitioned into dedicated controllers:

- **`BootstrapController`:** Coordinates application startup: workspace setup, background syntax highlighter prewarming (`prewarm_markdown_highlighters`), and graceful teardown. Lifetime widgets are cached prior to bootstrap execution to prevent race conditions where the welcome banner was dropped.
- **`CommandController`:** Owns the slash-command registry, fuzzy matching, and command dispatch (`app.commands.dispatch()`). Replaces legacy inlined command loops.
- **`STTController`:** The single source of truth for voice recording state (`is_recording`). Owns microphone button styling, pulse animations, and checks voice dependencies before state transitions.
- **`SessionController`:** Manages timeline mounting, session switching, new sessions, and turn rollbacks.

Legacy backward-compatibility properties (such as `@property def slash_commands`) and obsolete v0.2.0 configuration fallbacks have been purged; widgets query single sources of truth like `kernel.citrine_model` directly.

---

## Keyboard Shortcuts

Global shortcuts are bound in `CitrineOS.BINDINGS`:

| Shortcut | Action | Description | Options |
| --- | --- | --- | --- |
| `ctrl+c` | `quit` | Exit application | Default |
| `ctrl+l` | `clear_chat` | Clear active chat timeline | Default |
| `ctrl+h` | `home` | Return to home view / hero banner | `show=True` |
| `escape` | `abort` | Abort active agent turn or interrupt audio | `show=True` |
| `ctrl+b` | `toggle_sidebar` | Toggle left session panel | Default |
| `ctrl+y` | `copy_last` | Copy last agent response to system clipboard | `priority=True, show=True` |
| `ctrl+r` | `read_last` | Read last agent response aloud via Kokoro TTS | `priority=True, show=True` |

---

## Thread Safety in Textual

Textual runs an async event loop on the main thread. Agent reasoning and tool executions run in background worker threads.

**Hard Rule:** Never mutate widgets directly from a worker thread. Direct mutations cause silent race conditions or hard event loop panics.

Safe dispatch patterns:

1. **Message Passing (Preferred):** Post a message to the event loop:

   ```python
   self.post_message(MyCustomEvent(data))
   ```

2. **Thread Callbacks:** Dispatch directly via Textual's thread marshaler:

   ```python
   self.app.call_from_thread(self.my_widget_method, arg)
   ```

---

## Design System & Theme Engine (`theme.py`)

Citrine provides 11 curated color palettes with strict WCAG AA contrast ratios (>= 4.5:1 text-to-background):

- **Alchemical Themes:** `rubedo` (crimson/gold), `albedo` (high-clarity light mode), `nigredo` (deep OLED black), `emerald-tablet` (green/gold).
- **Developer Palettes:** `tokyo-night` (default), `catppuccin-mocha`, `nord`, `dracula`, `gruvbox-dark`, `rose-pine`, `one-dark-pro`.

### Styling Rules

- **Semantic Tokens:** Reference tokens defined in `theme.py` (`PRIMARY`, `SUCCESS`, `WARNING`, `DANGER`) or TCSS variables (`$c-primary`, `$c-bg`).
- **Icons:** Use predefined string constants from `theme.py` (`ICON_SUCCESS`, `ICON_TOOL`). Never hardcode raw emojis in UI widgets.
- **Layout Jitter:** Dynamic borders shift container geometry. Use matching `transparent` borders in default states so focused borders do not cause layout jumps.

---

## Timeline & Streaming Architecture

### The `WorkGroup` Container

Intermediate turn activity—thoughts, tool inputs, stdout streaming, and file diffs—mounts inside a collapsible `WorkGroup` widget:

```text
TurnHeader (Rule + turn number + timestamp)
UserMessage
WorkGroup (collapsible container)
├── _WorkGroupHeader (chevron + summary + runtime metrics)
└── _content (Vertical container)
    ├── ThinkingMessage (collapsible reasoning block)
    ├── AgentMessage (tool invocation parameters)
    ├── ToolTerminalWidget (stdout/stderr streaming terminal)
    └── AgentMessage (intermediate narration)
AgentMessage (final answer text)
└── [Optional] Vertical (.next-steps-container with interactive action buttons)
```

Upon turn completion, `WorkGroup` auto-collapses to a compact status badge (`✓ Completed (4 tools · 12s)`), keeping the chat history clean and readable.

### Auto-Scrolling Throttling

Auto-scroll invocations are throttled to 250ms intervals to eliminate UI jitter during high-throughput token streaming. If the operator scrolls upward manually, auto-scrolling disengages immediately.
