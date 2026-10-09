---
name: code-structure-cleanup
description: Use after an AI-built feature works but the code has duplicated mechanics, repeated API calls, or messy structure. Guides a cleanup pass that extracts reusable service-layer modules without changing behavior.
version: 1.0.0
author: David Ondrej / Michael Shimeles interview notes
license: MIT
---

# Code Structure Cleanup After Every Feature

## Overview

AI agents often take the easiest path: they create new functions instead of reusing existing ones. A feature can work while still leaving behind duplicated logic, inconsistent validation, repeated API calls, and code that future agents struggle to understand.

Run this cleanup pass after a feature works, not before.

## When to Use

- A feature works locally but the code feels duplicated or messy.
- The agent created similar helper functions in multiple files.
- You want future agents to pick up the codebase without confusion.
- You need a smaller, cleaner PR before review.

Do not use this as permission to redesign the whole app.

## Citrine-Specific Targets to Watch For

These are common duplication sites in Citrine:

- **Token estimation** inlined in callers instead of routed through `src/utils/llm_utils.estimate_tokens()`
- **Path construction** building `.citrine/` subdirectory strings by hand instead of using `src.core.paths`
- **Session persistence** logic duplicated across TUI and Web instead of going through `src.memory.session_store`
- **Tool dispatch** mechanics copied across flows instead of using `ToolExecutor` / `call_tool`
- **Diff generation** duplicated instead of using `file_ops.generate_unified_diff()` / `apply_edits_to_content()`
- **Argument deserialization** bypassing `tool_parser.sanitize_json_arguments()`

## What "Service Layer" Means

A service layer is a place for reusable mechanics:

- streaming an LLM response,
- estimating tokens,
- resolving a backend for a model,
- executing a tool,
- reading/writing session state to disk,
- parsing or normalizing tool arguments,
- generating or applying diffs.

The orchestration layer (agent loop, command handlers, UI bridges) decides **what** should happen. The service handles **how** it happens.

## Cleanup Prompt

```
The feature is working. Now do a code-structure cleanup pass.

Goal:
- Find duplicated runtime mechanics, repeated API calls, repeated parsing,
  repeated validation, or repeated business logic.
- Move repeated mechanics into reusable service-layer functions/modules.
- Keep domain policy in the calling orchestration layer.
- Do not change user-facing behavior.
- Keep the diff small.

Process:
1. Inspect the files touched by the feature.
2. Identify repeated logic and name the duplication clearly.
3. Propose the smallest service-layer extraction.
4. Implement it.
5. Run pytest tests/ and ruff check.
6. Always update AGENTS.md to document any new or modified SSOTs, contracts, or service boundaries.
7. Summarize exactly what got simpler.
```

## Good Outcome

Instead of 3 UI bridges each having their own slightly different token-counting logic, there is one call to `estimate_tokens()` that all 3 use.

## Common Pitfalls

1. **Refactoring the whole app.** Keep the scope tied to the feature.
2. **Renaming everything.** Naming churn makes PRs hard to review.
3. **Mixing cleanup with a new feature.** Cleanup is a separate pass.
4. **Only formatting code.** Pretty code can still contain duplicated logic.
5. **Moving domain policy into services.** Services handle mechanics, not approval gating, turn budgets, or error classification.
6. **Breaking SSOT.** If there's already a canonical source (`session_store`, `paths`, `estimate_tokens`), route through it — don't create a second one.
7. **Forgetting to update AGENTS.md.** If a service extraction changes an SSOT or introduces a canonical helper, AGENTS.md must reflect it immediately.

## Verification Checklist

- [ ] User-facing behavior stayed the same.
- [ ] Repeated mechanics were actually reduced.
- [ ] Calling files became simpler.
- [ ] `pytest tests/` passes.
- [ ] `ruff check` passes.
- [ ] Diff stayed focused on the feature area.
- [ ] No new SSOT violations (existing canonical sources still the sole authority).
- [ ] `AGENTS.md` updated with any new or modified SSOT rules, helpers, or contracts.
