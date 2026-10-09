# UI Conventions

## Framework & Directory Layout

The terminal interface runs on [Textual](https://textual.textualize.io/). Widgets handle display and user events; controllers manage domain state and dispatch. Textual itself is an optional extra (`citrine[tui]`): `src/tui/__init__.py` lazily re-exports `CitrineOS` and `run_tui`, raising an `ImportError` with `TUI_DISABLED_NOTICE` when the wheel is absent, so the rest of the codebase never imports Textual eagerly.

```text
src/tui/
├── __main__.py                 ← `python -m src.tui` entry point
├── app.py                      ← CitrineOS Textual app and run_tui launcher (extracted from main.py)
├── bridge.py                   ← UIBridgeMixin: AgentUIBridge implementation that posts typed Textual messages
├── command_provider.py         ← Command Palette integration (ctrl+p)
├── messages.py                 ← Typed Textual message classes posted by the bridge
├── theme.py                    ← WCAG AA color palettes and icon tokens
├── controllers/
│   ├── bootstrap_controller.py ← Startup setup, scribe wiring, highlighter prewarming
│   ├── command_controller.py   ← Slash-command action dispatch via src.core.commands
│   ├── memory_status_controller.py ← Memory badge updates
│   ├── murmur_controller.py    ← Idle timers and background thoughts
│   ├── session_controller.py   ← Session creation, switching, and timeline reconstruction
│   └── stt_controller.py       ← Recording state and mic button pulse animations
├── mixins/
│   └── message_handlers_mixin.py ← Centralized event handlers for CitrineOS
└── widgets/
    ├── agent_panel.py          ← Right sidebar (tool budget, active memory files)
    ├── banner.py               ← ASCII hero banner with width-responsive scaling
    ├── history_input.py        ← Prompt input with command history navigation
    ├── messages.py             ← TurnHeader, UserMessage, AgentMessage, ThinkingMessage, SystemMessage, and ToolTerminalWidget
    ├── session_panel.py        ← Left sidebar for past session navigation
    ├── slash_hints.py          ← Autocomplete popup for slash commands
    ├── status_bar.py           ← Model indicator, spinner, context bar, and TPS telemetry
    └── work_group.py           ← Collapsible container for turn reasoning and tool runs
```

---

## Controllers as Domain Authorities

`src/tui/app.py` (`CitrineOS`) is a thin composition root. Domain logic belongs in dedicated controllers:

- **`BootstrapController`:** Coordinates boot and teardown: workspace initialization, markdown syntax prewarming (`prewarm_markdown_highlighters`), and safe shutdown.
- **`CommandController`:** Routes slash commands through `src.core.commands` (`COMMAND_REGISTRY`, `SUPPORTED_MODES`, `resolve_command`, `CommandAction`). Validates execution modes against `SUPPORTED_MODES` (`agent`, `chat`, `plan`). For `/undo`, it delegates state pruning directly to `src.memory.rollback.rollback_turn_state`. For `/clear`, it wipes scratchpad notes via `MemoryScribe.clear_scratchpad()`. On model switch (`/model`), it updates both `agent.citrine_model` and `dispatcher.citrine_model` to keep status indicators consistent.
- **`STTController`:** Owns recording state (`is_recording`). Drives mic button styling and pulse animations; verifies voice dependencies via `is_stt_available()` before toggling.
- **`SessionController`:** Handles session creation, switching, and replaying turn logs into the timeline.
- **`MemoryStatusController`:** Updates dynamic memory indicators when files in `.citrine/memory/` change.
- **`MurmurController`:** Monitors inactivity timers to emit ambient reasoning when the agent is idle.

---

## Keyboard Shortcuts

Bindings registered in `CitrineOS.BINDINGS`. `ctrl+p` comes from Textual's built-in command palette; `CitrineOS.COMMANDS` adds `SlashCommandProvider` to it:

| Shortcut | Action | Description | Notes |
| --- | --- | --- | --- |
| `ctrl+c` | `quit` | Exit application | Default |
| `ctrl+l` | `clear_chat` | Clear active chat timeline | Default |
| `ctrl+h` | `home` | Return to home view / hero banner | `show=True` |
| `ctrl+p` | `command_palette` | Open Textual command palette with slash commands | `SlashCommandProvider` |
| `escape` | `abort` | Abort active agent turn or stop TTS | `show=True` |
| `ctrl+b` | `toggle_sidebar` | Toggle left session panel (`SessionPanel`) | Default |
| `ctrl+y` | `copy_last` | Copy last agent response to clipboard | `priority=True, show=True` |
| `ctrl+r` | `read_last` | Speak last response aloud via Kokoro TTS | `priority=True, show=True` |
| `pageup` | `scroll_up` | Scroll chat up one page | `show=True` |
| `pagedown` | `scroll_down` | Scroll chat down one page | `show=True` |
| `end` | `jump_to_bottom` | Jump chat to latest message | `show=True` |

---

## Input Handling & Interactive Widgets

### 1. Persistent Input History (`HistoryInput`)

The prompt area (`src/tui/widgets/history_input.py`) persists history across runs to `~/.citrine_prompt_history`:

- **History Navigation:** `↑` and `↓` arrow keys walk previous prompts.
- **Draft Retention:** If you type an uncommitted prompt, navigate up into history, and then navigate back down, your initial draft is restored.
- **Multi-Line Support:** `Shift+Enter` inserts newlines; `Enter` submits the prompt.

### 2. Live Slash Hints (`SlashHints`)

Typing `/` opens an autocomplete dropdown (`src/tui/widgets/slash_hints.py`) matching registered slash commands:

- `↑` and `↓` select matching commands.
- `Tab` or `Enter` autocompletes the selected slash command into the prompt input.

### 3. Interactive Next-Step Buttons (`AgentMessage`)

When an agent turn completes with suggested next steps, `AgentMessage` renders clickable action buttons directly below the response markdown. Clicking any button populates and immediately executes that prompt.

### 4. Pulsing Mic Recording Indicator (`STTController`)

When push-to-talk recording starts, the mic button (`#stt-toggle`) changes to a red stop icon (`🛑`), and an interval timer pulses the `.stt-recording-pulse` CSS class to provide clear visual feedback while listening.

---

## Thread Safety in Textual

Textual runs an async event loop on the main thread. Agent reasoning and tool executions run in background worker threads.

**Hard Rule:** Never mutate widgets directly from a worker thread. Doing so causes race conditions or crashes the event loop.

`UIBridgeMixin` (`src/tui/bridge.py`) already applies this rule for the agent loop. Each `AgentUIBridge` method posts a typed message from `src/tui/messages.py` (for example `StreamChunk`, `TurnResponse`, `ToolBudgetUpdate`), and `MessageHandlersMixin` handles it on the event loop.

Safe patterns for new code:

1. **Message Posting (Preferred):**

   ```python
   self.post_message(MyCustomEvent(data))
   ```

2. **Thread Marshalling:**

   ```python
   self.app.call_from_thread(self.my_widget_method, arg)
   ```

---

## Design System & Theme Engine (`theme.py`)

Citrine includes 11 color palettes targeting WCAG AA contrast (>= 4.5:1 text-to-background):

- **Alchemical:** `rubedo` (crimson/gold), `albedo` (high-contrast light mode), `nigredo` (deep OLED black), `smaragdina` (green/gold).
- **Developer Palettes:** `tokyo-night` (default), `catppuccin-mocha`, `nord`, `dracula`, `gruvbox-dark`, `rose-pine`, `one-dark`.

### Styling Rules

- **Semantic Tokens:** Use tokens defined in `theme.py` (`PRIMARY`, `SUCCESS`, `WARNING`, `DANGER`) or TCSS variables (`$c-primary`, `$c-bg`).
- **Icons:** Use string constants from `theme.py` (`ICON_SUCCESS`, `ICON_TOOL`). Do not hardcode raw emojis inside widgets.
- **Layout Jitter:** Dynamic borders alter element geometry. Keep matching `transparent` borders in default states so focus states do not jump.

---

## Timeline & Streaming Architecture

### The `WorkGroup` Container

Intermediate turn activity (thoughts, tool calls, stdout streaming, and file diffs) mounts inside a collapsible `WorkGroup` widget:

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

When a turn completes, `WorkGroup` collapses to a summary badge (`✓ Completed (4 tools · 12s)`), keeping conversation history readable.

### Auto-Scroll Throttling

`_throttled_scroll()` in `MessageHandlersMixin` limits auto-scroll to one call per 250ms (forced scrolls bypass it for turn boundaries) to eliminate UI jitter while streaming fast token runs. If the user scrolls up manually, auto-scroll disengages immediately.

For the Web UI counterpart architecture, including `WorkGroup.tsx`, `AgentMessage.tsx`, memoized timeline rows, and sandboxed visual widgets, refer to [`web_architecture.md`](web_architecture.md#44-visual-widgets--sandboxed-execution).
