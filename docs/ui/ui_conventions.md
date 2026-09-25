# UI Conventions

A guide to Citrine's Textual TUI architecture, including how widgets are built, our threading rules, and the design system.

## 1. Framework & Core Architecture

We use the [Textual](https://textual.textualize.io/) framework for the terminal UI.

- **Entry Point:** `main.py` defines the root application (`CitrineOS`).
- **Widgets:** All custom UI components live in `src/ui/widgets/`.
- **CSS:** Stylesheets are centralized in `citrine.tcss`.
- **Controllers:** We keep the UI clean by moving heavy logic into controllers (like `SessionController` or `STTController`).
- **Pre-warming:** We load markdown highlighters in the background on startup so the UI doesn't stutter on the very first message.

## 2. Key Bindings

Global keyboard shortcuts are defined in `main.py` in the `BINDINGS` list:

| Shortcut | Action | Description | Options |
| --- | --- | --- | --- |
| `ctrl+c` | `quit` | Exit the application | Default |
| `ctrl+l` | `clear_chat` | Clear active chat timeline | Default |
| `ctrl+h` | `home` | Reset workspace / return to home view | `show=True` |
| `escape` | `abort` | Abort runaway agent turn | `show=True` |
| `ctrl+b` | `toggle_sidebar` | Toggle left session sidebar | Default |
| `ctrl+y` | `copy_last` | Copy last agent response | `priority=True, show=True` |
| `ctrl+r` | `read_last` | Read last agent response aloud | `priority=True, show=True` |

**Important Note on Priorities:** If a child widget (like a text box) uses the same hotkey, the child will block the global app binding. Add `priority=True` to force it globally, and `show=True` to render it in the bottom footer.

## 3. UI Threading Rules

Textual is strict about threads. If you try to change a widget's text or CSS from a background worker thread, the app will crash or freeze.

**The Golden Rule:** Never mutate widgets directly from worker threads.

Instead, use one of these two safe dispatch methods:

1. **Message Passing:** Fire a message using `self.post_message(msg)`. The main event loop will catch it and update the UI safely.
2. **Callbacks:** Wrap your function call in `self.app.call_from_thread(callback, *args)`.

## 4. Design System & Themes

We use a centralized design system in `src/ui/theme.py`. There are 11 themes.

- **Alchemical Collection:** `rubedo` (crimson/gold), `albedo` (light mode), `nigredo` (oled black), `emerald-tablet` (green/gold).
- **Developer Classics:** `tokyo-night` (default), `catppuccin-mocha`, `nord`, `dracula`, `gruvbox-dark`, `rose-pine`, `one-dark-pro`.

### Styling Guidelines

- **Contrast:** We ensure WCAG AA contrast (>= 4.5:1 ratio) for text against backgrounds across all themes.
- **Variables:** Use semantic tokens from `theme.py` like `PRIMARY`, `SUCCESS`, `WARNING`, `DANGER`. In TCSS, these are available as variables like `$c-primary` or `$c-bg`.
- **Icons:** Always use the constants in `theme.py` (e.g. `ICON_SUCCESS`). Do not hardcode raw emojis.
- **Animations:** Textual's TCSS doesn't support `@keyframes`. If you want to animate something, use CSS `transition` or Textual's Python animation API (`self.styles.animate()`).
- **Layout Jitter:** Adding a border dynamically pushes content over. If you want a focus border, give the default state a `transparent` border of the same width so the text doesn't jump.

## 5. Streaming & Live Updates

### Text Streaming

The `AgentMessage` widget streams text in real-time. But for older messages loaded from history, we pre-render the full text and fade it in over 0.3 seconds. We no longer use "fake streaming" character-by-character delays because it's slow and breaks markdown parsing.

### Reasoning Traces

The `ThinkingMessage` widget renders the agent's internal `<think>` blocks. To keep the CPU from burning out on every token, we buffer the text and only flush the screen every 100ms. Once the agent is done thinking, the block auto-collapses to save screen real estate.

## 6. The WorkGroup Container

All the messy intermediate steps (thinking, reading files, running terminal commands) are hidden inside a collapsible `WorkGroup` container.

When the agent starts a turn, we open a `WorkGroup`. As tools run, they mount inside it. When the turn finishes, we collapse the whole group into a neat summary like `✓ Completed (4 tools · 12s)` and render the final answer below it.

## 7. Timeline Hierarchy

The main chat timeline (`#chat-timeline`) strictly orders widgets top-to-bottom like this:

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
    └── SystemMessage
AgentMessage (pre-rendered final response)
└── [Optional] Vertical (.next-steps-container with clickable action buttons)
```

## 8. State & Sidebars

- **Prompt Bar:** When the agent is thinking, the prompt input disables and shows a "Working..." indicator.
- **Status Bar:** The slim bar at the bottom. It shows the active model, a braille spinner, the turn counter, your context window usage (green/yellow/red), and Tokens-Per-Second.
- **Agent Panel (Right):** Hidden until you send the first prompt. Shows the files loaded in memory and a live progress bar of the agent's tool budget.
- **Session Panel (Left):** Your chat history. Clicking a session reloads the timeline from `chat_history.json`.

## 9. Auto-Scrolling

We rate-limit auto-scrolling to every 250ms so the screen doesn't violently jitter while text streams in. If the user scrolls up manually to read something, we immediately disable auto-scrolling so we don't yank the screen away from them.
