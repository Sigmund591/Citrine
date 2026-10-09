---
name: code-structure
description: Use when multiple workflows duplicate the same operational logic, when deciding what belongs in actions vs shared services, or when refactoring repeated operational blocks across domain flows. Use when adding new features that share mechanics with existing ones.
---

# Service Layer Architecture

## Overview

**Two-layer separation:** Orchestration layers decide the "why/when", while a service layer centralizes reusable operational mechanics (the "how").

This prevents duplicated code, inconsistent behavior, and bugs fixed in one path but not others.

## Citrine-Specific Conventions

- **Module boundaries:** One purpose per file. Don't inline cross-concern logic (`AGENTS.md` rule).
- **Tool creation:** Reusable tool mechanics go in `src/tools/`. Use `@toolbox.tool()` from `src.tools.tool_executor` with Pydantic-compatible type annotations.
- **API stability:** Preserve external signatures in core modules (`llm_adapter.py`, `agent_loop.py`). Service extractions must not break these.
- **Tokens:** Route per-message token estimation through `src/utils/llm_utils.estimate_tokens()` — don't inline estimation logic in callers.
- **Path resolution:** All workspace paths through `src.core.paths`. Never construct `.citrine/` subdirectory strings by hand.
- **Session state:** `SessionLog.chat_history` is the single source of truth. Don't duplicate state across callers.
- **Dead code:** Delete dead code entirely when extracting to services. No commented-out features.

## When to Use

- Multiple callers need the same low-level operation (token estimation, path resolution, session persistence, tool dispatch)
- You're copy-pasting operational logic between modules
- A bug fix in one flow doesn't propagate to others doing the same thing
- Adding a new feature that shares mechanics with existing flows

**Don't use when:** Logic is truly domain-specific and used by only one caller.

## Core Pattern

```
Orchestration Layer (agent_loop, commands, UI bridges)   Service Layer (src/utils, src/memory, src/tools)
├── owns domain rules & policy                           ├── owns reusable operations
├── owns state transitions                               ├── owns provider/SDK interactions
├── owns auth/approval checks                            ├── owns I/O details (disk, LLM, audio)
├── owns failure classification                          ├── owns health checks / readiness
├── owns retries / user-facing errors                    └── returns structured results (dataclasses)
└── calls service functions
```

**Rule of thumb:**
- "What this agent flow means" → keep in orchestration
- "How to do this operation reliably" → move to service layer

## Quick Reference

| Design Principle | Do | Don't |
|---|---|---|
| API shape | Composable capability blocks | One giant "do everything" method |
| Inputs/outputs | Explicit params, structured dataclass returns | Hidden global state, reaching into `chat_history` directly |
| Migration | Extract one block, replace one caller, verify, then migrate rest | Refactor everything at once |
| Domain logic | Keep approval gating, error classification in orchestration | Let service mutate `chat_history` directly |
| Extraction trigger | Logic repeated across 2+ callers | Logic used once (over-abstraction) |

## Designing Service Functions

Design as **capability blocks**, not monoliths:

```python
# Good: composable, each caller chooses what to use
estimate_tokens(messages)
resolve_backend_for_model(model_name)
generate_unified_diff(original, modified)
apply_edits_to_content(content, edits)
sanitize_json_arguments(raw_args)
```

Each function should:
- Accept all required data as **explicit parameters**
- Return **structured outputs** (dataclasses like `ToolExecutionResult`, `SyntaxCheckResult`)
- Never reach into `SessionLog` or global state directly
- Make failure explicit — structured results, not swallowed exceptions

## Migration Checklist

When extracting shared logic:

1. Write the flow in orchestration code first (clear behavior)
2. Mark repeated operational chunks across callers
3. Extract **only** repeated, non-domain chunks to service
4. Replace one caller → run `pytest tests/` + `ruff check` → replace remaining callers
5. Keep domain policy in orchestration (approval gating, turn budget, error messages)
6. Confirm external signatures in `llm_adapter.py` and `agent_loop.py` are unchanged
7. Update `AGENTS.md` to document any new or modified SSOTs, helpers, or contracts

## Anti-Patterns

| Anti-Pattern | Problem |
|---|---|
| **God service** | One huge function hides all control flow |
| **Leaky service** | Service mutates `chat_history` or calls `request_and_wait_approval()` directly |
| **Inconsistent API** | Each function uses different argument styles and error semantics |
| **Over-abstraction** | Extracting logic used by only one caller |
| **Inlined SSOT** | Duplicating path construction, token estimation, or session persistence instead of using the canonical source |

## Mental Model

```
New feature? → Write in orchestration first → See repeated ops? → Extract to service
                                             → No repetition?  → Keep in orchestration
```

**Actions orchestrate domain rules. The service layer centralizes reusable operational mechanics with a composable, explicit-input API.**
