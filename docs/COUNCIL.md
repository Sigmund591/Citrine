# Council: Mixture-of-Agents Advisors

**Status:** Implementation plan. Nothing in this document exists in code yet.
**Scope:** V1 is the foundation and is the subject of most of this document. V2 (experimental personas and smarter cadences) appears in §11. V1 must leave room for it without building it.
**Surfaces:** The backend and the web app are in V1. The TUI gets no-op bridge methods in V1; its UI comes later.

---

## 1. What It Is

Council lets a **local acting model** (the *aggregator*: `qwen3.5:9b`, `ornith-1.5:9b` or `gemma4:12b`) receive **private advice from cloud models** (the *advisors*) before it works on a user turn.

```text
                    ┌──────────────────────────────┐
 user turn ───────► │  advisor view of the session │  (text only, no system prompt,
                    └──────────────┬───────────────┘   tool results truncated)
                  ┌────────────────┼────────────────┐
                  ▼                ▼                ▼     parallel, hard deadline,
          [deepseek-v4-flash] [glm-5.3-flash]  [gemini-flash]   once per user turn
                  └────────────────┼────────────────┘
                                   ▼
                  <council_guidance> … </council_guidance>
                                   ▼
          local model (Ollama, already loaded) runs the normal ReAct loop:
          tools, final_answer, recovery: unchanged
```

The pattern is taken from Hermes Agent's MoA implementation (`agent/moa_loop.py`), with changes for Citrine's situation. Hermes has a strong aggregator and pays for every loop step. Citrine has a small local aggregator that costs nothing per step.

| Concern | Hermes | Citrine Council |
| --- | --- | --- |
| Aggregator | Cloud frontier model (billed every step) | Local 9–12B model (free every step) |
| Advisor cadence | `user_turn` default | `user_turn` only in V1 |
| Fan-out mechanism | `ThreadPoolExecutor`; stragglers cannot be killed | `asyncio.wait` with a deadline; stragglers are **cancelled** |
| Cache key for "same turn" | Hash of the message prefix every iteration | Index of the last user event: O(1), no hashing |
| Guidance placement | Trailing user message, re-sent every iteration | Appended to the turn's user message, so it stays in the prefix for the whole turn |
| Advisor knowledge of tools | None (system prompt stripped) | Compact tool roster (names and one-line summaries) |
| Advisor output shape | Free prose | Short structured plan (PLAN / RISKS / DONE WHEN) sized for a small reader |

### Non-goals for V1

- Advisors never call tools, never see the system prompt, and never write to `chat_history`.
- No advisor personas or role prompts (V2, experimental).
- No re-consulting in the middle of a turn (V2 `on_stall`).
- No TUI rendering (no-op bridge methods only).

---

## 2. Design Principles

1. **The loop does not know about the council.** `agent_loop.py` gets two small hooks and nothing else. Its external signatures do not change (AGENTS.md: *Preserve the API*).
2. **The council must never make a turn worse than running without it.** Every failure path (timeout, 429, bad key, every advisor failing) falls back silently to the plain local turn, with at most one inline notice.
3. **Latency is bounded and mostly hidden.** Fan-out starts *before* `bootstrap_turn()` and overlaps with it. A hard deadline caps the rest.
4. **The prompt prefix stays cache-stable.** The system prompt and history bytes are unchanged. Guidance is added once per turn at a fixed position, so Ollama's prefix cache (`num_keep: 8192`) keeps working for iterations 2+.
5. **Privacy is opt-in.** The council is off by default. Turning it on in the web app shows a one-time consent step, because the conversation, including truncated tool output, leaves the machine.
6. **It is built for V2.** Advisor slots are dataclasses with a reserved `persona` field. The advisor system prompt is a policy file under `.citrine/prompts/council/`, so V2 personas are additional files rather than code changes.

---

## 3. Module Layout and Ownership

The layers follow `import-linter`: `src.agents → src.kernel → src.utils → src.core`. The kernel must not import agents, tools or memory.

| Module | Layer | Purpose |
| --- | --- | --- |
| `src/kernel/council.py` **(new)** | kernel | Parallel advisor fan-out with a deadline. It takes plain message lists and returns `AdvisorResult`s. |
| `src/agents/council.py` **(new)** | agents | `CouncilCoordinator`: when to consult, the advisor view of `SessionLog`, the guidance block, and UI events. |
| `src/utils/redact.py` **(new)** | utils | Pre-compiled secret-shape redaction for text that leaves the machine. |
| `src/kernel/kernel_adapter.py` | kernel | **Additive change only:** optional per-call `backend` and `max_retries` (see §4.1). |
| `src/agents/agent_loop.py` | agents | Two hooks: start the council task in `execute_turn`, and inject guidance at iteration 0 in `run_loop`. |
| `src/agents/interfaces.py` | agents | Three new `AgentUIBridge` methods (§6.1). |
| `src/core/config.py` / `config.default.yaml` | core | New `council:` section (§5). |
| `.citrine/prompts/council/advisor.md` **(new)** | prompts | Advisor policy with `<success_criteria>` / `<failure_conditions>`. |
| `web/bridge.py`, `web/session.py`, `web/server.py` | web | Council events, `/council` command, `set_council` message, `/api/council`. |
| `web/frontend/src/components/CouncilBlock.tsx`, `CouncilPanel.tsx` **(new)** | web | Timeline block and settings tab (§8). |

Required module headers (repo convention):

```python
# Citrine v0.3.0
# src/kernel/council.py
# Purpose: Parallel advisor fan-out with a hard deadline.
# Owns: advisor request construction, concurrent dispatch, deadline + cancellation,
#       output sanitation, per-advisor usage/cost capture.
# Does NOT own: when to consult (cadence), the advisor view of history, guidance
#       rendering/injection, UI events — see src/agents/council.py.
```

```python
# Citrine v0.3.0
# src/agents/council.py
# Purpose: Decides when the council advises a turn and hands its guidance to the loop.
# Owns: per-turn cadence cache, SessionLog → advisor view projection, guidance
#       rendering, <council_guidance> injection, council UI events, council.json record.
# Does NOT own: model transport or retries (kernel_adapter.py), fan-out/deadline
#       (src/kernel/council.py), context trimming (history.manage_context_budget).
```

Also add both modules to the AGENTS.md ownership table, and add `<council_guidance>` to the list of static XML tags in *XML Boundaries*.

---

## 4. Backend Design (V1)

### 4.1 Kernel: per-call backend (additive, API-stable)

`KernelAdapter` is currently tied to one backend (`self.backend`). `set_backend()` **mutates the shared `kernel` config dict** (`self.config` is the object returned by `citrine_config.raw()["kernel"]`). Advisors must therefore never call `set_backend()`, because it would switch the whole app to OpenRouter in the middle of a turn. Add an optional per-call override instead:

```python
# kernel_adapter.py — additive keyword-only params; existing callers unchanged.
def _prepare_litellm_kwargs(
    self, request: KernelRequest, stream: bool = False, backend: str | None = None
) -> tuple[dict, list]:
    backend = backend or self.backend
    base_url = self.base_url if backend == self.backend else self._base_url_for(backend)
    ...  # replace every `self.backend` / `self.base_url` read below with the locals

async def generate(
    self, request: KernelRequest, *, backend: str | None = None, max_retries: int | None = None
) -> KernelResponse:
    kwargs, messages = self._prepare_litellm_kwargs(request, stream=False, backend=backend)
    retries = self.max_retries if max_retries is None else max_retries
    for attempt in range(retries + 1):
        ...  # existing body; retry/backoff logic reused as-is
```

`_base_url_for(backend)` is `_resolve_backend_settings()` rewritten as a pure function that returns a value instead of assigning to `self`. `_resolve_backend_settings()` then calls it. This change is shared with the rest of the codebase and should land as its own commit with tests in `tests/kernel/test_kernel_adapter_retries.py`.

Advisors call `generate(..., max_retries=0)`. The council deadline governs, so a backoff sleep must never use up the deadline.

### 4.2 Kernel: fan-out client (`src/kernel/council.py`)

```python
import asyncio
import re
import time
from dataclasses import dataclass
from typing import Callable, Literal

import litellm

from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter
from src.utils.llm_utils import truncate_head

# Pre-compiled at module scope (hot path per advisor response).
# Advisors must advise in prose; strip anything tool-call-shaped so a 9B
# aggregator cannot copy it back as a real call.
_RE_TOOLCALL_SHAPE = re.compile(
    r"<tool_call>.*?</tool_call>|<function=[^>]*>.*?</function>|```json\s*\{\s*\"(?:name|tool)\".*?```",
    re.DOTALL,
)


@dataclass(slots=True, frozen=True)
class AdvisorSpec:
    backend: str
    model: str
    label: str
    persona: str | None = None  # V2 (experimental). Parsed and validated, ignored in V1.


@dataclass(slots=True)
class AdvisorResult:
    label: str
    status: Literal["ok", "failed", "timeout"]
    text: str
    latency_s: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None


class CouncilClient:
    __slots__ = ("_kernel",)

    def __init__(self, kernel: KernelAdapter) -> None:
        self._kernel = kernel

    async def consult(
        self,
        specs: tuple[AdvisorSpec, ...],
        messages: list[dict],
        *,
        deadline_s: float,
        max_tokens: int,
        temperature: float,
        max_chars: int,
        on_result: Callable[[AdvisorResult], None],
    ) -> list[AdvisorResult]:
        """Ask every advisor concurrently; return whatever finished before the deadline.

        Never raises. Pending requests are cancelled at the deadline. Unlike a thread
        pool, asyncio cancellation actually closes the in-flight HTTP request.
        """
        start = time.perf_counter()
        tasks = {
            asyncio.create_task(self._ask(s, messages, max_tokens, temperature, max_chars, start)): s
            for s in specs
        }
        results: list[AdvisorResult] = []
        pending = set(tasks)
        try:
            while pending:
                remaining = deadline_s - (time.perf_counter() - start)
                if remaining <= 0:
                    break
                done, pending = await asyncio.wait(
                    pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    result = task.result()  # _ask never raises
                    results.append(result)
                    on_result(result)       # UI row flips live, as each advisor lands
        finally:
            elapsed = time.perf_counter() - start
            for task in pending:
                task.cancel()
                spec = tasks[task]
                late = AdvisorResult(spec.label, "timeout", "", elapsed)
                results.append(late)
                on_result(late)
        return results

    async def _ask(self, spec, messages, max_tokens, temperature, max_chars, start) -> AdvisorResult:
        request = KernelRequest(
            messages=messages, model=spec.model, max_output_tokens=max_tokens,
            temperature=temperature, enable_thinking=False,
            # Truthy on purpose: a falsy context_window makes _calculate_telemetry_metrics
            # fall back to litellm.get_max_tokens() lookups on the hot path.
            context_window=_ADVISOR_CONTEXT_HINT,
        )
        try:
            resp = await self._kernel.generate(request, backend=spec.backend, max_retries=0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — one advisor failing must not fail the turn
            return AdvisorResult(spec.label, "failed", str(exc)[:200], time.perf_counter() - start)
        text = truncate_head(_RE_TOOLCALL_SHAPE.sub("", resp.text).strip(), max_chars)
        return AdvisorResult(
            spec.label, "ok" if text else "failed", text, time.perf_counter() - start,
            resp.prompt_tokens or 0, resp.completion_tokens or 0,
            _cost(spec, resp.prompt_tokens or 0, resp.completion_tokens or 0),
        )


def _cost(spec: AdvisorSpec, p_tok: int, c_tok: int) -> float | None:
    try:
        prompt_cost, completion_cost = litellm.cost_per_token(
            model=f"{spec.backend}/{spec.model}", prompt_tokens=p_tok, completion_tokens=c_tok
        )
        return prompt_cost + completion_cost
    except Exception:  # unknown pricing (local models, new slugs)
        return None
```

Notes:

- `enable_thinking=False` for advisors. Reasoning tokens would add latency, and the advice is meant to be the thinking. (V2 may allow a per-advisor `reasoning` setting.)
- **Do not add `litellm` imports anywhere new.** `src/kernel/council.py` is imported only by `src/agents/council.py`, which is already downstream of `kernel_adapter`, so cold start (~1.33 s of LiteLLM import) is unchanged (PERFORMANCE_AUDIT §2).
- `KernelRequest.context_window` is required by the schema, and it only feeds telemetry for advisors. Pass a truthy module constant (`_ADVISOR_CONTEXT_HINT`, e.g. `view_token_budget + advisor_max_tokens`). A `0` would send `_calculate_telemetry_metrics` into its `litellm.get_max_tokens()` fallback on every advisor call.

### 4.3 Agents: the coordinator (`src/agents/council.py`)

#### Advisor view: built from typed `SessionLog` events, not from the request payload

`SessionLog.events` are already typed (`user | assistant | tool | notice`), so there is nothing to un-stamp or parse. The view is built **backwards** within a token budget, then reversed once. This is the same append-then-`list.reverse()` pattern the `truncate_lines_middle` fix introduced (PERFORMANCE_AUDIT §3.4):

```python
from collections import deque

import orjson

from src.utils.llm_utils import estimate_tokens, truncate_output
from src.utils.redact import redact_secrets

_ADVISORY_REQUEST = (
    "[The conversation above is the current state of the task. Advise the acting agent "
    "using the required PLAN / RISKS / DONE WHEN format.]"
)


def build_advisor_view(
    events, *, token_budget: int, tool_chars: int, share_tool_results: bool, redact: bool
) -> list[dict]:
    """SessionLog events → strictly alternating user/assistant text for advisors.

    - notices are dropped (Citrine-internal steering, meaningless to advisors)
    - tool calls are rendered inline; tool results are folded into the preceding
      assistant message as truncated previews (no `tool` role → no strict-provider 400s)
    - newest-first accumulation under `token_budget`, then a single reverse()
    - always ends on a user message (Anthropic/Gemini treat trailing assistant as prefill)
    """
    view: list[dict] = []
    used = 0
    for e in reversed(events):
        if e.kind == "notice":
            continue
        if e.kind == "tool":
            if not share_tool_results:
                continue
            text = f"[tool result: {truncate_output(e.content or '', max_chars=tool_chars)}]"
            role = "assistant"
        elif e.kind == "assistant":
            parts = [e.content.strip()] if e.content and e.content.strip() else []
            parts.extend(
                f"[called {tc['function']['name']}({_args_preview(tc['function'].get('arguments'))})]"
                for tc in (e.tool_calls or ())
            )
            if not parts:
                continue
            text, role = "\n".join(parts), "assistant"
        else:  # user
            text, role = e.content or "", "user"
        if redact:
            text = redact_secrets(text)
        cost = estimate_tokens(text)          # single source of truth (AGENTS.md)
        if used + cost > token_budget and view:
            break
        used += cost
        # Walking backwards: fold same-role neighbours by prepending into the last entry.
        if view and view[-1]["role"] == role:
            view[-1]["content"] = f"{text}\n{view[-1]['content']}"
        else:
            view.append({"role": role, "content": text})
    view.reverse()                             # C-level, O(n)
    if view and view[0]["role"] == "assistant":
        view.pop(0)                            # budget cut mid-exchange: start on a user turn
    if not view or view[-1]["role"] == "assistant":
        view.append({"role": "user", "content": _ADVISORY_REQUEST})
    return view


def _args_preview(args, limit: int = 160) -> str:
    if isinstance(args, str):
        raw = args
    else:
        raw = orjson.dumps(args, default=str).decode()   # SIMD JSON (PERFORMANCE_AUDIT §3.4)
    return raw if len(raw) <= limit else f"{raw[:limit]}…"
```

The prepend-merge (`f"{text}\n{view[-1]['content']}"`) only happens when events of the same role sit next to each other, which is rare (tool result folding). Build the fold with a small `parts` list and a single `"\n".join(...)` if profiling shows otherwise.

#### Cadence cache: O(1) and no hashing

Hermes hashes the message prefix on every iteration to detect "same user turn". Citrine already knows the answer: the council runs once, at turn start, from `execute_turn`. The cache only needs to protect against re-entry (the stuck-agent recovery paths and forced finalization call the kernel again within the same turn):

```python
self._cache_key: tuple[int, str] | None = None   # (index of last user event, preset)
```

Iterations 2+ reuse the same rendered guidance string. No new advisor calls are made, and no rendering or hashing is repeated.

#### Overlapping with turn bootstrap

The user event is appended to `SessionLog` *before* `execute_turn` runs (`user_goal = session_log.events[-1].content`). The advisor view can therefore be built immediately, and the network fan-out overlaps with `bootstrap_turn()` (prompt assembly, memory, working-memory reads):

```python
# agent_loop.py — execute_turn (hook 1 of 2). Signature unchanged.
council_task = self.council.start(session_log, active_mode)   # None when disabled / wrong mode
setup = await bootstrap_turn(...)                              # runs while advisors think
...
await self.run_loop(..., )  # run_loop reads self.council.pending — no signature change
```

```python
# agent_loop.py — run_loop, just before KernelRequest is built (hook 2 of 2).
if iteration == 0 or self.council.has_guidance:
    guidance = await self.council.guidance()      # awaits remaining deadline at most once
    if guidance:
        loop_messages = inject_guidance(loop_messages, guidance)
```

`CouncilCoordinator.start()` returns immediately. It calls `asyncio.create_task(...)`, emits `council_begin`, and sets status `"Consulting council"`. If the web user aborts, the task is cancelled together with the agent task. `guidance()` must `await` inside `try/finally` and cancel the task on `CancelledError`, following the same abort-safety rule as `wait_for_approval`.

#### Guidance rendering and injection

```python
def render_guidance(results: list[AdvisorResult], min_ok: int) -> str | None:
    ok = [r for r in results if r.status == "ok"]
    if len(ok) < min_ok:
        return None
    parts = [
        "<council_guidance>\n",
        f"Private advice from {len(ok)} external advisor model(s). They saw a text-only, "
        "truncated view of this session and cannot act or see full tool output. Treat it as "
        "suggestions: verify against the transcript, you remain the decision-maker, and all "
        "normal rules (including final_answer) still apply.\n",
    ]
    parts.extend(f"\n## Advisor {i} — {r.label}\n{r.text}\n" for i, r in enumerate(ok, 1))
    parts.append("</council_guidance>")
    return "".join(parts)                     # buffered join (PERFORMANCE_AUDIT §3.1)


def inject_guidance(messages: list[dict], guidance: str) -> list[dict]:
    """Append guidance to THIS turn's user message in a per-request copy.

    Never touches SessionLog/chat_history (single source of truth stays clean). Appending
    to the existing user message (rather than adding a user message after it) keeps
    strict user/assistant alternation for Gemma/Qwen chat templates, and because the
    message sits before every assistant/tool message of the turn, iterations 2+ replay
    the identical prefix and hit Ollama's prompt cache.
    """
    out = list(messages)
    for i in range(len(out) - 1, -1, -1):
        m = out[i]
        if m.get("role") == "user" and not str(m.get("content", "")).startswith("<system_notice>"):
            out[i] = {**m, "content": f"{m['content']}\n\n{guidance}"}
            break
    return out
```

**Cache trade-off, stated explicitly:** guidance exists only for the turn it was made in. On the *next* turn the previous user message goes back to its plain bytes, so the prompt prefix diverges at that point and the previous turn's tail is prefilled once more. Persisting guidance into `SessionLog` would avoid that, but it would grow the context every turn and pollute memory and search, which is the wrong trade for a 64K-context 9B model. `manage_context_budget` hollowing already causes the same kind of divergence between turns.

#### Advisor prompt (`.citrine/prompts/council/advisor.md`)

Loaded once and cached on the coordinator. It is assembled with a **compact tool roster** (tool names plus the first sentence of each description, from `tool_registry.get_litellm_tools()`, cached per tool-set signature) so that advice names real Citrine tools:

```markdown
You are an advisor to a small local AI agent ("the acting agent") running in Citrine.
You cannot run tools or see files; the acting agent can. Tools available to it:
{tool_roster}

<success_criteria>
- Respond in exactly this format, under 250 words total:
  PLAN: up to 5 numbered steps, naming the tools above where relevant
  RISKS: up to 3 bullets — likely mistakes, missing information, dead ends
  DONE WHEN: one line describing what a correct final answer must contain
- Be concrete and specific to this conversation.
</success_criteria>

<failure_conditions>
- Emitting tool-call syntax, JSON tool objects, or code meant to be executed as a call.
- Claiming to have run, read, fetched or verified anything.
- Answering the user directly instead of advising the agent.
</failure_conditions>
```

The fixed format exists because of the aggregator's size. A 9B model follows a five-line numbered plan far more reliably than three essays of free-form advice. The whole guidance block is ~300 tokens × N advisors, prefilled once per turn.

#### Turn record (`council.json`)

At turn end the coordinator writes one `orjson` record into `setup.turn_dir`: preset, per-advisor model, status, latency, tokens, cost, and the (redacted) text. This follows the existing "single write at turn end" pattern in `scribe.write_turn`. It uses `path.write_bytes(orjson.dumps(record, option=orjson.OPT_INDENT_2))` and runs through `asyncio.to_thread`. It feeds evals, web history reload (V1.1) and cost reporting. It never enters `chat_history.json`.

#### Rolling stats

`self._latencies = deque(maxlen=20)` (O(1) eviction, as in `StagnationDetector`) keeps per-advisor p50 latency for the web panel. It lives on the coordinator and is never module-level, because web sessions run concurrently (see the `session_scope` ContextVar refactor).

### 4.4 Redaction (`src/utils/redact.py`)

This is a minimal, pre-compiled, one-pass redactor for text leaving the machine. It is on by default whenever the council is enabled:

```python
_RE_SECRETS = re.compile(
    r"(?P<key>sk-(?:or-)?[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|xox[abpr]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)"
    r"|(?P<env>\b[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*\s*[=:]\s*)\S+"
)

def redact_secrets(text: str) -> str:
    return _RE_SECRETS.sub(lambda m: f"{m.group('env')}[redacted]" if m.group("env") else "[redacted]", text)
```

The `utils` layer is dependency-free, as the import contract requires. Add unit tests for each pattern, plus a negative test to confirm SHAs, line numbers and timestamps are left untouched.

---

## 5. Configuration

New section in `.citrine/config.default.yaml` (documented in `docs/CONFIG.md`):

```yaml
# Council: cloud advisor models that brief the local model once per user turn (Mixture of Agents).
council:
  enabled: false                    # Off by default. Web toggle / `/council on` flips it per session.
  preset: default                   # Which entry under presets: to use.
  modes: [agent, plan]              # Active modes. `chat` is excluded by default (no tools to plan).
  deadline_seconds: 20              # Hard cap on the fan-out. Stragglers are cancelled, not awaited.
  min_advisors: 1                   # Fewer successful advisors than this → no guidance this turn.
  advisor_max_tokens: 600           # Output cap per advisor (latency is dominated by output length).
  advisor_temperature: 0.3
  advisor_max_chars: 2000           # Post-sanitation hard cap per advisor block.
  view_token_budget: 12000          # Advisor view budget (estimate_tokens). Newest events kept first.
  tool_result_chars: 1500           # Per tool-result preview in the advisor view.
  share_tool_results: true          # false = advisors see only user/assistant text and tool-call names.
  redact_secrets: true
  save_records: true                # Write <turn_dir>/council.json.
  presets:
    default:
      advisors:
        - { backend: openrouter, model: deepseek/deepseek-v4-flash-0731 }
        - { backend: openrouter, model: z-ai/glm-5.3-flash }
    fully-local:                    # Allowed, but Ollama serializes models on one GPU; see §9.
      advisors:
        - { backend: ollama, model: gemma4_12b_citrine:latest }
  experimental:
    personas: false                 # V2 gate; `persona:` on an advisor is ignored while false.
```

Validation (in `CouncilCoordinator.__init__`, re-read on `config.reload()`):

- Unknown backend, or missing API key for a cloud backend: that advisor is disabled, with **one** `ui.warn` per session rather than one per turn.
- An advisor whose `(backend, model)` equals the active aggregator is removed. Asking itself adds nothing.
- A `persona` key while `experimental.personas: false` is kept but ignored, and logged at debug level. This way V2 configs load cleanly on V1.

---

## 6. Agent ↔ UI Protocol

### 6.1 `AgentUIBridge` additions (`src/agents/interfaces.py`)

```python
# ── Council (Mixture of Agents) ──────────────────────────────────────
def council_begin(self, advisors: List[dict]) -> None:
    """Fan-out started. advisors: [{"label", "backend", "model"}]."""
    ...

def council_advisor(self, label: str, status: str, latency_s: float, text: str,
                    tokens: int = 0, cost_usd: Optional[float] = None) -> None:
    """One advisor finished: status in {"ok", "failed", "timeout"}."""
    ...

def council_end(self, used: int, total: int, elapsed_s: float, cached: bool) -> None:
    """Guidance is ready (or skipped when used == 0)."""
    ...
```

All three must be implemented in:

- `web/bridge.py`: `put_nowait` JSON events (§6.2).
- `src/ui/bridge.py`: **no-ops in V1**. TUI rendering comes later.
- `evals/run_evals.py` `MockUI`: **strictly synchronous no-ops** (see CLAUDE.md: async stubs swallow coroutines and empty the trace).

### 6.2 WebSocket events

| Direction | `type` | Payload | Notes |
| --- | --- | --- | --- |
| S→C | `council_state` | `enabled`, `preset`, `advisors[]`, `presets[]`, `consented` | Sent in `session_init` and after any change. |
| S→C | `council_start` | `advisors[]` (`label`, `backend`, `model`) | Opens a Council block in the current work group. |
| S→C | `council_advisor` | `label`, `status`, `latency_ms`, `text`, `tokens`, `cost_usd` | One per advisor, in completion order. |
| S→C | `council_end` | `used`, `total`, `elapsed_ms`, `cached` | Finalizes the block. |
| C→S | `set_council` | `enabled?`, `preset?`, `consented?` | Per-session. Server echoes `council_state`. |

REST: `GET /api/council` returns presets, a per-advisor key-availability check (booleans only, never keys), and the rolling p50 latencies. `POST /api/council` persists preset edits to `config.yaml` (same path as `/api/models/select`).

Slash commands (`web/session.py::handle_command`, added to `/help`): `/council on|off|status`, alias `/cn`. `/council <preset>` switches preset.

---

## 7. Latency and Cost Budget (targets to verify with evals)

| Phase | Without council | With council (V1) |
| --- | --- | --- |
| Turn start → first local token | bootstrap + prefill | max(bootstrap, **slowest advisor ≤ deadline**) + prefill + ~N×300 guidance tokens |
| Iterations 2+ | unchanged | unchanged (no advisor calls; guidance already in cached prefix) |
| Cloud spend | 0 | N advisor calls per **user turn** (not per tool step) |
| VRAM | aggregator only | aggregator only (cloud advisors) |

Ways to keep the first number low:

- Flash-tier advisors with capped output (`advisor_max_tokens: 600`). Output length dominates advisor latency.
- The fan-out overlaps with `bootstrap_turn()` (§4.3).
- Straggler cancellation. A slow advisor costs at most `deadline_seconds`, and `min_advisors: 1` lets the turn proceed as soon as the deadline passes with at least one result.
- **Planned V1.1 option** `quorum_early_exit`: return as soon as K of N advisors are done *and* a short grace period (e.g. 1.5 s) has passed. This saves the time spent waiting on a tail-latency straggler, at the cost of occasionally dropping one advisor.

Add a guard to `tests/test_performance_regression.py`: `build_advisor_view` over a synthetic 200-event session plus `render_guidance` must finish in < 5 ms. The purpose is to keep the pre-network work negligible.

---

## 8. Web App UX (V1)

### 8.1 Where the council appears

**1. Status bar chip** (next to `ModelSelector`):

```text
 ● Idle   qwen3.5_9b_citrine ▾  ◆ Local   ⚖ Council · 2 ▾    ctx 12%   tools 0/15
```

- **Off:** the chip is dim (`text-dim`) and reads `⚖ Council`.
- **On:** `text-accent`, with the advisor count.
- **Failing:** `text-warning` plus a tooltip, e.g. "OPENROUTER_API_KEY missing".
- Clicking it opens a small popover (upward, like `ModelSelector`) with an on/off switch, preset radio list, and "Settings…", which opens the panel tab below.
- New status state `Consulting council` gets its own icon/colour in `StatusBar.statusColor/statusIcon` (`⚖`, `text-accent`).

**2. Council block in the work group** (new `CouncilBlock.tsx`, `kind: 'council'`). It is always the first block of the turn:

```text
┌ ⚖ Council ─────────────────────────────── consulting… 2.4s ┐
│ ◐ deepseek-v4-flash        openrouter                       │
│ ● glm-5.3-flash            openrouter          1.9s  412 tok │
└─────────────────────────────────────────────────────────────┘
          ↓ (council_end)
┌ ⚖ Council · 2/2 advised · 3.1s · $0.0004 ─────────────── ▸ ┐   (auto-collapses)
└─────────────────────────────────────────────────────────────┘
          ↓ (expanded)
│ ● deepseek-v4-flash  3.1s ▾                                 │
│   PLAN: 1. search_code for "retry"… 2. read_file …          │
│   RISKS: • …                                                │
│   DONE WHEN: …                                              │
│ ✕ glm-5.3-flash  timed out (20s)                            │
```

- Rows appear in `pending` state on `council_start` and change as each `council_advisor` event arrives. This is live progress, not a spinner followed by everything at once.
- The block auto-collapses on `council_end`, the same as `ThinkingBlock`, and stays out of the way while the local model streams.
- If `used == 0`, the block collapses into a one-line notice: `⚖ Council unavailable this turn, continuing solo`. There is no error card, because the turn itself is healthy.
- Advice is rendered as markdown with the same component `AgentMessage` uses. Each row has a Copy button. The `ToolTerminal` styling is not reused: this is prose, not stdout.

**3. `Council` tab in `AgentStatePanel`** (alongside `state` / `capabilities`):

- Enable switch and preset selector.
- **Advisor list:** each row has provider and model dropdowns that reuse `ModelSelector`'s provider-scoped lists, filtered to non-Ollama backends by default, plus a key-status dot and p50 latency. Up to 4 advisors, with add and remove.
- **Behaviour:** deadline slider (5–60 s), "Share tool output with advisors" switch, "Redact secrets" switch (locked on unless `share_tool_results` is off).
- **Last turn:** latency per advisor, tokens, cost. **This session:** total council cost.
- **Experimental (V2)** section: rendered disabled with a "coming soon" label in V1. This shows users where personas will live without shipping them.

### 8.2 Consent flow (first enable)

The first time a session enables the council while `consented` is false, show a modal:

> **Share this conversation with cloud advisors?**
> Council sends your messages, the agent's replies, and truncated tool output (e.g. file contents) to **OpenRouter** (`deepseek-v4-flash`, `glm-5.3-flash`). Obvious secrets are redacted. Your local model still does all the work.
> ☐ Don't share tool output  [Cancel] [Enable Council]

Consent is persisted server-side (`council.consented: true` in `config.yaml`) so it survives browser changes. A `localStorage` copy is only used to skip the flash of the modal, per the "browser storage for conveniences only" rule.

### 8.3 Frontend state changes

- `types.ts`: `CouncilBlock { kind: 'council'; advisors: CouncilRow[]; finalized; used; total; elapsedMs; cached }`, `CouncilRow { label; backend; model; status: 'pending'|'ok'|'failed'|'timeout'; latencyMs?; text?; tokens?; costUsd? }`, a `CouncilState` on `SessionState`, and the new `ServerEvent` / `ClientMessage` variants from §6.2.
- `reducer.ts`: `council_start` pushes a block into the active turn's work group. `council_advisor` updates the row by `label` (immutable update). `council_end` finalizes it. `council_state` updates `SessionState.council`.
- **History reload (V1.1):** `reconstruct_turns_from_events` reads `<turn_dir>/council.json` when present, so the block survives reloading a session.

### 8.4 Accessibility and themes

- Use theme tokens only (`accent`, `warning`, `dim`, `rule-subtle`), never hex values. The block must look right in all 11 themes, including the light Albedo theme.
- Status is never shown by colour alone. Every row has a glyph (`◐ ● ✕ ⏱`) and text.
- Rows are `<button aria-expanded>` elements, and the chip popover is keyboard-navigable, the same as `ThemeSelector`.

---

## 9. Model-Specific Notes (qwen3.5:9b / ornith-1.5:9b / gemma4:12b)

- **Context:** gemma4 runs at `num_ctx 65536` and qwen3.5 at `65535` (from the Modelfiles). Guidance adds ~N×300 tokens once per turn. With 2 advisors this is ~1% of the window. It is charged *after* `manage_context_budget` ran, so it must stay small relative to `max_output_tokens` reserve, just like the ephemeral budget notices. Enforce this with `advisor_max_chars`.
- **Strict templates:** Gemma-family chat templates are strict about role alternation. §4.3 appends guidance into the existing user message for this reason, and never adds a second consecutive user message.
- **Tool-call copying:** 9B models can echo tool-call-shaped text from context. The advisor prompt forbids it and `_RE_TOOLCALL_SHAPE` strips it. `extract_xml_tools` remains the backstop on the aggregator side.
- **Fully-local preset:** it works (advisors on `backend: ollama`), but with `keep_alive: -1` and one GPU, Ollama loads each advisor model in turn, so model swapping dominates the cost. Ship it as a documented option with a warning in the panel ("Local advisors run one at a time and may take minutes per turn"). Do not make it the default.

---

## 10. Testing and Evaluation

### Unit tests (mock `litellm.acompletion`; no network, following the repo convention)

| File | Covers |
| --- | --- |
| `tests/kernel/test_kernel_adapter_backend_override.py` | `backend=` override builds correct kwargs per backend. `set_backend` is never called. The shared config dict is untouched. `max_retries=0` makes no retry attempt. |
| `tests/kernel/test_council_client.py` | Concurrency: 3 advisors × 1 s mock sleep finish in ≈1 s. Deadline cancels stragglers, which become `timeout` results. One advisor raising gives `failed` while the others succeed. Tool-call-shaped output is stripped. `on_result` order matches completion order. |
| `tests/agents/test_council_view.py` | No `tool` roles. Strict alternation. Ends on `user`. Notices dropped. Budget keeps the newest events. `share_tool_results=False` omits results. Redaction applied. |
| `tests/agents/test_council_coordinator.py` | One fan-out per user turn even across 5 iterations and a stuck-agent recovery (acompletion call count == N). `inject_guidance` never mutates `SessionLog.events`. `min_advisors` gate. Abort cancels the pending task (no dangling task warnings). |
| `tests/utils/test_redact.py` | Each secret pattern is caught, and SHAs, line numbers and timestamps are left unchanged. |
| `tests/web/test_council_events.py` | Bridge event order `council_start → council_advisor* → council_end`. `set_council` round-trip. `/council` command. `session_init` carries `council_state`. |
| `tests/test_performance_regression.py` | View and render guard (< 5 ms on 200 events). `ruff --select=PERF` stays at 0. |

### A/B evaluation (the gate for calling V1 "worth it")

Run `evals/run_evals.py` for each aggregator (`qwen3.5_9b_citrine`, `ornith_1.5_9b_citrine`, `gemma4_12b_citrine`) with the council **off vs on** (`default` preset), using the same task set and seed (`seed: 42` is already pinned for Ollama). Record per task:

- judge score and pass rate
- iterations and tool calls per turn (fewer is expected if planning improved)
- stuck-agent recoveries triggered
- wall time to `final_answer`, and council share of that
- council cost from `council.json`

**Promotion rule:** V1 is recommended for a model only if pass rate improves by at least 5 points without a wall-time regression greater than the deadline. The results go in a table in this document.

---

## 11. V2 (Experimental): Personas and Smarter Cadence

V1 reserves the hooks for these features. None of them ship in V1.

### 11.1 Personas (behind `council.experimental.personas: true`)

Every advisor in V1 shares one prompt. Any diversity comes only from the different model families. V2 lets each advisor slot carry a role:

```yaml
presets:
  review:
    advisors:
      - { backend: openrouter, model: deepseek/deepseek-v4-flash-0731, persona: planner }
      - { backend: openrouter, model: z-ai/glm-5.3-flash,              persona: critic }
      - { backend: openrouter, model: google/gemini-3.8-flash,         persona: verifier }
```

- Persona prompts are files at `.citrine/prompts/council/personas/<name>.md` (e.g. **planner:** steps and tool order; **critic:** unverified assumptions and likely failure; **verifier:** what evidence proves the task is done). Each is appended to `advisor.md`, so the base rules, including the no-tool-call rule, always apply.
- The UI shows the persona as a badge on each advisor row, and the panel gets a persona dropdown per advisor.
- **Why it is experimental:** role prompting has mixed evidence, while model diversity has stronger evidence behind it. It needs its own A/B comparison (same models, personas on vs off) before it becomes a default. It becomes most interesting in the **fully-local** preset: one loaded model with three personas avoids VRAM swapping and still gets different perspectives.

### 11.2 Other V2 candidates

| Feature | Idea | Hook reserved in V1 |
| --- | --- | --- |
| `cadence: on_stall` | Re-consult mid-turn when `StagnationDetector` fires, a tool errors twice, or the soft budget is hit. This helps small models exactly where they get lost. | The coordinator's cache key already includes the user-event index. Add a stall epoch. |
| Condensed guidance | The fastest advisor merges all advice into one plan before it reaches the aggregator. This adds one serial hop but gives a 9B model less to read. | `render_guidance` is one function. Swap it behind a flag. |
| Advisor reasoning | Per-advisor `reasoning: low|high` for thinking-capable cloud models. | `AdvisorSpec` is a frozen dataclass. Add the field. |
| TUI surface | Collapsible council panel in `src/ui/widgets/` via `UIBridgeMixin`. | Bridge methods exist as no-ops. |
| History reload | Web reconstruction from `council.json`. | Record written in V1 (planned for V1.1). |

---

## 12. Delivery Plan

Each phase ends with `pytest tests/`, `ruff check .`, `lint-imports`, and a `python -m web` smoke run. Commit messages use Conventional Commits.

1. **`refactor(kernel)`**: per-call `backend` and `max_retries` on `KernelAdapter` (§4.1) and `_base_url_for`, with tests. No behaviour change.
2. **`feat(kernel)`**: `src/kernel/council.py` fan-out client and `src/utils/redact.py`, with tests.
3. **`feat(agents)`**: `CouncilCoordinator`, the advisor view, `advisor.md` prompt, the two `agent_loop.py` hooks, the `AgentUIBridge` methods (TUI and MockUI no-ops), and the `council:` config with a `docs/CONFIG.md` entry.
4. **`feat(web)`**: bridge events, `set_council`, `/council`, `/api/council`, and `session_init` state.
5. **`feat(web)`**: frontend chip, `CouncilBlock`, `Council` panel tab, consent modal, and a `docs/WEB_ARCHITECTURE.md` protocol table update.
6. **`test(evals)`**: A/B runs for the three local models, with results recorded in §10.
7. **V1.1**: `quorum_early_exit`, and history reload from `council.json`.

## 13. Open Questions

1. **Default advisors.** Should V1 default to two cheap flash models, or one flash model plus one stronger model for harder planning? The A/B evals should decide.
2. **Chat mode.** Excluded by default. Is a council useful for pure conversation, or just cost?
3. **Consent scope.** Should consent be per workspace or global? A per-workspace `config.yaml` makes it per install today.
4. **Cost display.** `litellm.cost_per_token` coverage for new OpenRouter slugs may lag. Show "—" rather than $0 when pricing is unknown.
