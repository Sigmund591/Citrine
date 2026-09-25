# Prompt Architecture

Citrine's prompt design relies heavily on structural guardrails rather than long-winded system instructions. If we want the agent to behave a certain way, we enforce it in code, not prose.

Where other agent frameworks use massive system prompts full of personas and behavioral rules, Citrine keeps the prompt minimal.

| Behavior | Enforced By | Not By |
| --- | --- | --- |
| Stopping after budget | `tools=None` in API request | Prompt text saying "please stop" |
| Workspace security | `_resolve_path()` checks in python | A "stay in workspace" instruction |
| Returning final answers | `final_answer` strict JSON schema | A directive to "summarize your results" |

The prompt just tells the model what its job is. The underlying architecture physically prevents it from breaking the rules.

We organize this approach using a layered framework (L0–L6). Each layer builds on the one below it, starting from raw token decoding up to agent evaluation.

## L0: Token Control

This layer controls token generation directly at the inference engine before text even matters.

- **Sampling:** We tune `min_p` and `temperature` dynamically based on the task type.
- **Grammars & Prefilling:** (Planned) We intend to use engine-level constraints to guarantee 100% syntactic compliance and prefill assistant responses to bypass introductory filler.

## L1: Context Layout & Caching

Where we put text matters for cost and speed.

To maximize prefix cache hits, we strictly separate stable context from volatile context:

1. **Stable (Top):** Core identity, rules, and success criteria go at the top. Since these rarely change, they hit the prefix cache almost every time.
2. **Volatile (Bottom):** Active memory, environment variables (like time and git status), and mode definitions go at the absolute end so they don't invalidate the cache for the stable prefix.

## L2: Instruction Design

How we write the actual text in the prompt:

- **Affirmative Redirection:** We don't use negative constraints. LLMs use additive attention, so telling a model "Do not X" actually activates tokens for X. Instead of "Do not log transient actions", we write "Record exclusively long-term traits."
- **High-Density Formatting:** We avoid narrative paragraphs. Instructions are compressed into dense, prefix-labeled bullet points inside XML boundaries.
- **State-Based Framing:** We isolate logic into specific bounds (like `<success_criteria>` and `<failure_conditions>`).

## L3: Reasoning & Thinking

How we handle test-time compute:

- **Native Reasoning:** For models like DeepSeek-R1 or o-series, we let them think freely in their native `<think>` blocks.
- **Format Attractors:** Reasoning models often get trapped in their think channels and stop generating. We mandate the use of the `final_answer` tool because the structural JSON syntax physically pulls the model out of the think loop.

## L4: Action Interface

How the agent talks to tools:

- **Schema Prompting:** Tool parameter names are micro-prompts. A field named `customer_full_name` anchors generation much better than `cust_nm`.
- **Enum Restraints:** We use strict Enums to convert wide-open generation tasks into predictable classification choices.

## L5: System Composition

How we handle multi-step flows without bloating the prompt:

- **Progressive Disclosure:** Instead of loading every playbook into the system prompt (which wastes tokens and attention), the agent discovers skills using `list_skills` and selectively injects them using `load_skill`.
- **Mid-Loop Corrections:** If the agent gets stuck or exhausts its budget, the ReAct loop injects a `<system_notice>` mid-flight to correct its course.

## L6: Assurance Boundaries

The final formatting step before the payload hits the backend. `SessionLog.to_request()` applies consistent XML tags to every event so the model never gets confused:

- `<system_notice>`: Mid-loop corrections.
- `<working_memory>`: The agent's running hypotheses.
- `<execution_metrics>`: Time elapsed and historical turn numbers for tools.
- `<environment>`: Injected at the tail end to ground the LLM in the current time and workspace state.

## Appendix: Anti-Patterns

Avoid these prompt engineering myths unless you have rigorous local tests:

- **Parameter Anchoring:** Telling the model "You are a 70B parameter model" does nothing mechanistically.
- **Distillation Lensing:** Telling a small local model to "emulate Claude" silently breaks when the model distribution changes.
