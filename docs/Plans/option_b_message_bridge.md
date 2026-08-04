# Option B: Message-Based Bridge Redesign

> [!NOTE]
> This is a **future plan** — not for immediate execution. The current `@work(thread=True)` approach (Option A) works and is shipping. This document captures the architecture for a full bridge redesign when the time comes.

## Problem Statement

The current bridge (`UIBridgeMixin`) uses `_invoke()` → `call_from_thread()` to marshal UI updates from the worker thread to the Textual event loop. This works, but has structural limitations:

| Issue | Impact |
|---|---|
| **Every UI call blocks the worker thread** | `call_from_thread` is synchronous — the worker waits for each callback to complete. If the compositor is busy (e.g., rendering a large Markdown widget), the worker stalls. |
| **No natural batching** | Rapid-fire calls (stream chunks, TPS updates) each incur a cross-thread round-trip. The `stream_flush_ms` batching in `streaming.py` mitigates this, but it's an ad-hoc workaround layered on top. |
| **ContextVar propagation** | Worker threads don't inherit `ContextVar` state. We manually propagate `_executor_var` at the top of `run_orchestrator_turn`. Every new `ContextVar` added to the codebase needs the same treatment. |
| **Closure allocation per call** | Every bridge method wraps its body in `def _do(): ... self._invoke(_do)` — a closure for every single UI update. |
| **Dual-path complexity** | `_invoke` checks `threading.get_ident()` to decide between direct call and `call_from_thread`. This dual-path logic exists because the bridge was originally designed for both threading models. With Option A locked in, the direct-call path only fires from main-thread callers like `action_abort`. |

## Proposed Architecture: Textual Messages

Replace `_invoke(func)` with **typed Textual `Message` objects** posted via `self.post_message()`. Textual's message queue is thread-safe, non-blocking, and integrates natively with the compositor's render cycle.

### Core Principle

```
Worker Thread                    Main Thread (Event Loop)
─────────────                    ────────────────────────
agent calls                      Textual dequeues message
self.ui.update_status("X")  ──►  on_status_update handler
                                 sets reactive, triggers repaint
(does NOT block)                 (batched with next compositor frame)
```

The worker **never blocks**. Messages accumulate in Textual's internal queue and are processed during the next event loop tick. Multiple messages within the same frame are processed together, giving natural batching.

### Message Catalog

```python
# src/ui/messages.py

from textual.message import Message

class StatusUpdate(Message):
    """Agent phase change."""
    def __init__(self, state: str | None = None, tps: float | None = None, 
                 ctx_pct: float | None = None):
        super().__init__()
        self.state = state
        self.tps = tps
        self.ctx_pct = ctx_pct

class StreamBegin(Message):
    """Open a new streaming panel."""
    def __init__(self, title: str, kind: str, style: str):
        super().__init__()
        self.title = title
        self.kind = kind
        self.style = style

class StreamChunk(Message):
    """Append text to the active streaming panel."""
    def __init__(self, text: str):
        super().__init__()
        self.text = text

class StreamFinalize(Message):
    """Close the active streaming panel."""
    pass

class MountTerminal(Message):
    """Create a tool execution terminal widget."""
    def __init__(self, tool_call_id: str, tool_name: str, target: str):
        super().__init__()
        self.tool_call_id = tool_call_id
        self.tool_name = tool_name
        self.target = target

class TerminalOutput(Message):
    """Write text to a tool terminal."""
    def __init__(self, tool_call_id: str, text: str):
        super().__init__()
        self.tool_call_id = tool_call_id
        self.text = text

class ToolCallComplete(Message):
    """Mark a tool call as finished."""
    def __init__(self, tool_name: str, target: str, status: str):
        super().__init__()
        self.tool_name = tool_name
        self.target = target
        self.status = status

class ToolBudgetUpdate(Message):
    """Update the tool budget display."""
    def __init__(self, used: int, total: int):
        super().__init__()
        self.used = used
        self.total = total

class SystemNotice(Message):
    """Display an info/warning/error message."""
    def __init__(self, text: str, level: str = "info"):
        super().__init__()
        self.text = text
        self.level = level

class TurnResponse(Message):
    """Mount the final response and close the work group."""
    def __init__(self, content: str, title: str, next_steps: list[str] | None = None):
        super().__init__()
        self.content = content
        self.title = title
        self.next_steps = next_steps

class PrepareTurn(Message):
    """Open a new work group for a turn."""
    def __init__(self, turn_number: int):
        super().__init__()
        self.turn_number = turn_number

class ReenableInput(Message):
    """Re-enable the prompt bar after turn completion."""
    pass
```

### Bridge Redesign

The current `UIBridgeMixin` becomes a **thin dispatcher** — each public method just posts a message:

```python
# src/ui/bridge.py (Option B)

class UIBridgeMixin(BaseClass):
    """Thread-safe UI bridge using Textual's native message system.
    
    All public methods are safe to call from any thread. They post
    typed messages to the Textual event loop, which processes them
    during the next compositor frame.
    """

    def update_status(self, state=None, tps=None, ctx_pct=None) -> None:
        self.post_message(StatusUpdate(state=state, tps=tps, ctx_pct=ctx_pct))

    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None:
        self.post_message(StreamBegin(title, kind, style))

    def stream_chunk(self, chunk: str) -> None:
        self.post_message(StreamChunk(chunk))

    def stream_finalize(self) -> None:
        self.post_message(StreamFinalize())

    def present_turn_response(self, content: str, title: str = "Agent",
                              next_steps: list[str] | None = None) -> None:
        self.post_message(TurnResponse(content, title, next_steps))

    # ... etc for all bridge methods
```

### Handler Registration

Message handlers live on the App class (or a mixin), using Textual's `on_<message>` convention:

```python
# In main.py or a dedicated mixin

def on_status_update(self, event: StatusUpdate) -> None:
    if self._status_bar:
        if event.state is not None:
            self._status_bar.state = event.state
        if event.tps is not None:
            self._status_bar.tps = event.tps
        if event.ctx_pct is not None:
            self._status_bar.ctx_pct = event.ctx_pct

def on_stream_begin(self, event: StreamBegin) -> None:
    if getattr(self, "_active_stream", None) is not None:
        if hasattr(self._active_stream, "finalize_stream"):
            self._active_stream.finalize_stream()
    
    if event.kind == "agent":
        timeline = getattr(self, "_timeline", None)
        if timeline is not None:
            for container in timeline.query(".next-steps-container"):
                container.remove()
        self._active_stream = AgentMessage(title=event.title, style=event.style)
        self._mount_to_work_group_or_timeline(self._active_stream)
    # ... etc

def on_turn_response(self, event: TurnResponse) -> None:
    # Phase 1: finalize work group
    wg = getattr(self, "_active_work_group", None)
    if wg is not None:
        wg.strip_agent_messages(event.content)
        wg.finalize()
    self._active_work_group = None
    
    # Phase 2: mount response
    msg = AgentMessage(content=event.content, title=event.title,
                       style="cyan", next_steps=event.next_steps)
    if self._timeline:
        self._timeline.mount(msg)
    self._throttled_scroll(force=True)
```

### Agent Interface Changes

The `AgentUI` interface ([interfaces.py](file:///mnt/970_Evo/Projects/Citrine/src/agents/interfaces.py)) stays unchanged — the agent layer still calls `self.ui.update_status(...)`, `self.ui.stream_chunk(...)`, etc. Only the implementation behind those methods changes from `_invoke(closure)` to `post_message(TypedMessage)`.

### Threading Model Change

With message-based posting, the agent loop can go **back to `@work(exclusive=True)` without `thread=True`** — running as an async task on the main event loop. The key difference is that `post_message` is non-blocking (just a queue append), so it doesn't need cross-thread marshaling. The `ContextVar` problem also disappears because there's no separate thread.

However, the async-on-main-loop model still requires `await asyncio.sleep(0)` or equivalent yields at key points to let the compositor render. The advantage over the current Option A is:

| Aspect | Option A (thread=True) | Option B (messages) |
|---|---|---|
| Worker blocks on UI? | Yes (call_from_thread) | No (post_message is fire-and-forget) |
| ContextVar propagation | Manual | Automatic (same thread) |
| Closure overhead | One per call | Zero (typed messages) |
| Batching | None (1 call = 1 round-trip) | Natural (messages batch per frame) |
| Yield points needed? | No | Yes, at key transitions |
| Complexity | Low (just add thread=True) | Medium (new message types + handlers) |

### Optional: Hybrid Model

You could also keep `thread=True` but replace `_invoke` with `post_message`. This gives you the best of both worlds:
- Worker thread doesn't block on UI (non-blocking post)
- No yield points needed (separate thread)
- No ContextVar issues (propagate once, or store executor on self)
- Natural message batching

The tradeoff is slightly more latency between the agent posting a status update and the UI rendering it (one event loop tick), but this is imperceptible to users.

## Migration Strategy

### Phase 1: Define Messages (No behavioral change)
- Create `src/ui/messages.py` with all message types
- Add handler stubs to main.py
- No changes to bridge.py yet

### Phase 2: Dual-Write Bridge
- Each bridge method posts the message AND calls the old `_invoke` path
- Verify handlers fire correctly via logging
- Remove old `_invoke` calls one by one as handlers are validated

### Phase 3: Remove `_invoke`
- Delete the `_invoke` method and all closure wrappers
- Bridge methods become one-liners (`post_message(...)`)
- Remove `_main_thread_id` tracking
- Optionally switch back to `@work(exclusive=True)` without `thread=True`

### Phase 4: Cleanup
- Remove ContextVar propagation in `run_orchestrator_turn`
- Update `AgentUI` interface docstrings
- Update `UI_CONVENTIONS.md` and `REACT_LOOP.md`

## Files Affected

| File | Change |
|---|---|
| `src/ui/messages.py` | **[NEW]** — Message catalog |
| `src/ui/bridge.py` | Replace `_invoke` closures with `post_message` |
| `main.py` | Add `on_*` message handlers, remove ContextVar propagation |
| `src/agents/interfaces.py` | Docstring updates only — API unchanged |
| `docs/UI_CONVENTIONS.md` | Document message-based architecture |
| `docs/REACT_LOOP.md` | Update threading model section |

## Risks

> [!WARNING]
> **Ordering guarantees.** `post_message` preserves FIFO order within a single poster, but if multiple async tasks post concurrently, interleaving is possible. With `exclusive=True`, only one agent turn runs at a time, so this shouldn't be an issue. But if background agents (Dream, Librarian) also post UI messages, ordering between them and the main agent is non-deterministic.

> [!WARNING]
> **Lost messages on crash.** If the agent crashes mid-turn, queued messages (like a pending `TurnResponse`) may never fire. The `finally` block in `run_orchestrator_turn` handles cleanup, but with fire-and-forget messages, you lose the `call_from_thread` guarantee that the cleanup completed before proceeding. Add a synchronous `call_from_thread` specifically in the `finally` block for critical cleanup (like `_reenable_input`).

> [!IMPORTANT]  
> **`present_turn_response` atomicity.** The current single-`_invoke` version guarantees that work group collapse and response mount happen in one frame. With `post_message`, they're separate messages. Combine them into a single `TurnResponse` message (as shown above) to preserve atomicity.
