# Design Note: Conversation-State Layer Rebuild (Phase 2)

**Status:** DRAFT — awaiting sign-off before implementation.
**Scope:** `src/agents/agent_loop.py`, `src/agents/history.py`, `src/agents/middleware.py`, `src/memory/memory_scribe.py`, session restore in `src/ui/mixins/session_mixin.py`.

## Problem

A single assistant message currently exists in up to five representations, written
by four different authors:

| Representation | Writer | Notes |
|---|---|---|
| `chat_history` | TUI creates it, agent mutates it via `append_history` | The de-facto source of truth |
| `request_messages` | `PromptMiddleware.format_request`, rebuilt every loop iteration | Metadata re-stamped here |
| `loop_messages` | `_dispatch_tool_calls` appends, discarded each iteration | Dual-write of every tool result |
| `turn.md` / `chat_history.json` / FTS / `session_raw.log` | `MemoryScribe`, at different points | Persists stamped/wrapped content |
| `_tokens` cache | `append_history` + `estimate_tokens` | Leaks into `chat_history.json` |

Metadata stamping happens in three places with three formats (`main.py` turn
prefix, `agent_loop.py` tool-result wrapper, middleware prefix injection).
Consequences: stale token caches, persisted internal fields, duplicated writes,
and every bug class found in the July 2026 architecture review.

## Proposal

One append-only event log per session, owned by a `SessionLog` object, with pure
projection functions. Nothing else holds message state.

### Event schema

```python
@dataclass
class TurnEvent:
    kind: str          # "user" | "assistant" | "tool" | "notice"
    content: str       # RAW text — no metadata prefixes, no <tool_result> wrappers
    timestamp: str
    turn: int
    name: str | None = None            # tool name, for kind == "tool"
    tool_calls: list | None = None     # for kind == "assistant"
    tool_call_id: str | None = None    # for kind == "tool"
    unlocked_tools: list[str] | None = None
```

Key changes from today's entries:

- **`content` is raw.** The `[Metadata: ...]` prefix and `<tool_result>` wrapper
  are applied by the request projection, never stored. (`raw_content` becomes
  redundant and is dropped.)
- **`kind: "notice"`** replaces system nudges stored as fake user messages
  (budget warnings, stagnation intercepts, error nudges). The request projection
  renders them as `role: user`; persistence and the dream loop can distinguish
  them from real user input.
- **No `_tokens` field.** Token estimates live in a cache inside the projection
  layer, keyed by event identity (id()-keyed WeakValueDictionary or an internal
  monotonic event id), invalidated automatically because events are immutable.

### Projections (pure functions of the log)

1. **`to_request(system_content, mode, budget) -> list[dict]`**
   Absorbs, in order: metadata stamping (one format, one place), large-payload
   auto-framing (from middleware), `<tool_result>` wrapping, tool-result
   hollowing + oldest-drop trimming (from `manage_context_budget`, with
   `reserve_tokens`), and *ephemeral* items — the semantic injection and
   per-iteration budget notices are appended to the projected list only.
   `PromptMiddleware` is deleted; `history.py` keeps only the trimming
   algorithm, now called exclusively from here.

2. **`to_disk() / from_disk(path)`**
   `chat_history.json` gains `{"schema_version": 2, "events": [...]}`. Events
   serialize exactly as the dataclass — raw content, no caches. `turn.md` and
   the FTS insert render from the same events.

3. **UI restore projection.** Live UI stays event-driven through the existing
   bridge (unchanged). Session restore (`session_mixin.load_session`) renders
   from the log instead of from stamped JSON content.

### The loop after the rebuild

`run_loop` holds no message lists. It appends events to the log and calls
`log.to_request(...)` at the top of each iteration. `loop_messages` disappears;
the dual `append_history` + `loop_messages.append` pairs become single
`log.append(...)` calls. `DispatchResult`/`TurnContext` shrink accordingly.

## Migration

- **Read-both, write-v2** (recommended): `from_disk` detects a missing
  `schema_version` and maps v1 entries — strips `_tokens`, strips recognized
  metadata prefixes/wrappers from content, maps `role` → `kind` (user messages
  whose content starts with `<system_notice>` become `kind: "notice"`).
  ~25 lines, keeps every existing session loadable.
- Alternative: v2-only, old sessions render read-only. Simpler, loses replay of
  `unlocked_tools` for old sessions (already the accepted trade-off) plus
  restore of old sessions entirely. Not recommended.

## Implementation plan (3 PRs, each independently green)

1. **PR A — introduce `SessionLog`** (`src/agents/session_log.py`) with
   `append`, `to_disk`, `from_disk` + v1 migration. MemoryScribe persists from
   it; `chat_history` list stays as a thin adapter view so nothing else changes.
   Golden-file tests: v1 fixture in → v2 out.
2. **PR B — request projection.** `to_request` replaces middleware + the
   `manage_context_budget` call site + all stamping/wrapping in the loop.
   Behavior-equivalence test: projected request for a recorded session matches
   today's output (modulo the double-stamp bugs being fixed).
3. **PR C — single writer.** Delete `loop_messages`, dual writes, and
   `raw_content`; session restore reads the log. Run `evals/run_evals.py`
   before/after as the regression gate.

## Open questions (decide before PR A)

1. Read-both migration vs. v2-only? (Recommendation: read-both.)
2. Should `session_raw.log` (dream-loop input) also render from the log, or
   stay as the separate raw stream? (Recommendation: render from the log —
   one fewer writer — but the dream prompt consumes it, so verify chronology
   output is byte-compatible first.)
3. Keep `turn.md` per-turn markdown at all, or fold into `chat_history.json`
   only? (Recommendation: keep — it is the human-audit surface.)
