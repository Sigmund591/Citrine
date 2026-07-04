# Prompt Strategy & Stance

> Citrine's prompt philosophy — how system prompts are designed, why they're minimal, and the runtime injection taxonomy.

## Overview

Citrine's prompt strategy is built on a single axiom: **architecture, not prose, should enforce behavior.**

Most agent systems invest hundreds of lines in system prompts — elaborate personas, exhaustive rule lists, emotional instructions. Citrine inverts this. The system prompt is deliberately compressed, and the behaviors that matter are enforced structurally:

| Behavior | Enforced By | Not By |
| --- | --- | --- |
| "Don't call tools after budget" | `tools=None` in `KernelRequest` | Prompt text saying "please stop" |
| "Don't read your own system prompt" | `_is_system_prompt()` check in file tools | A rule in the system prompt |
| "Always use `final_response` to answer" | Tool interception in the ReAct loop | A directive in the prompt |
| "Don't repeat stale tool calls" | Signature-based loop detection | Instructions to "vary your approach" |
| "Don't escape the workspace" | `_resolve_path()` security check | A "stay in workspace" instruction |

The prompt tells the model *what* it can do. The architecture ensures it *can't* do what it shouldn't.

This is the "Less is More" principle from the AGENTS.md rulebook:

> **Prompt Philosophy (Less is More)**: Keep system prompts purely functional. Avoid imposing heavy behavioral personas or subjective traits in context files. Rely on the system architecture (ReAct loops, validation pipelines) to enforce structural correctness, eliminating the Attention Tax on underlying models.

---

## The Attention Tax & Instruction Density

Every instruction in a system prompt competes for the model's attention. Dense, behaviorally-heavy prompts create what Citrine calls the **Attention Tax** — the more rules you write, the less reliably the model follows any individual one.

Research demonstrates that task-adherence degrades sharply as simultaneous instruction density rises, a phenomenon known as the "Single-Prompt Ceiling."

### Progressive Disclosure (Skill Loading)

To bypass the Single-Prompt Ceiling, Citrine uses **Progressive Disclosure**. Rather than stuffing all guidelines into the root system prompt, Citrine only loads invariants (identity, safety, core loop). Complex guidelines and tool playbooks are disclosed as metadata-only entries in an `<available_skills>` block. The agent must explicitly invoke `load_skill` to inject the heavy instructions into context only when needed.

### The "Pink Elephant" (Affirmative Redirection)

Citrine avoids negative constraints ("Do not", "Never") in favor of **Affirmative Redirection**. LLMs use additive attention mechanisms; when you tell a model "Do not do X", you heavily activate the tokens for X, forcing the model to expend compute suppressing it.

- **Weak (Negative):** "Do not log transient actions."
- **Strong (Affirmative):** "Record exclusively long-term traits and core skill levels."

### State-Based Framing

Instead of pleading with the model not to do something within the main instruction body, Citrine isolates negative constraints into explicit `<failure_conditions>` and `<success_criteria>` XML blocks. This separates task logic from boundary enforcement, allowing the model's test-time compute to evaluate its own output against rigid failure states.

### ReAct Streaming vs. Field-Order CoT

Some architectures force models to think by defining a `rationale` field inside a JSON schema (Field-Order CoT) before the `action` field. Citrine deliberately rejects this in favor of a standard **ReAct Loop**. By allowing the model to emit free-text thoughts *before* invoking a structured tool call, Citrine avoids JSON-streaming UX nightmares and preserves optimal reasoning for models that perform better when not constrained by strict grammars.

---

## The Three Prompt Personas

Citrine has three distinct LLM-facing prompts, each optimized for a different cognitive mode:

### 1. The Agent — `identity.md`

**Location**: `.citrine/prompts/identity.md`
**Purpose**: Core operating system for the interactive ReAct agent.
**Structure**:

```text
<core_directives>       ← The single most important rule: evidentiary integrity
<memory_architecture>   ← How to navigate the memory system
<system_workflow>       ← Skill discovery and tool constraints
<success_criteria>      ← Affirmative success conditions
<failure_conditions>    ← State-based boundary constraints
```

### 2. The Dreamer — `dream.md`

**Location**: `.citrine/prompts/dream.md`
**Purpose**: Background consolidation daemon — synthesize session logs into durable knowledge.
**Opinionated stances:**

- **USER.md is NOT an event log.** Only persistent psychological traits.
- **Append-first, don't rewrite.** Do not re-emit the current state if there is nothing new.

### 3. The Librarian — `librarian.md`

**Location**: `.citrine/prompts/librarian.md`
**Purpose**: Adversarial editor — forge staging files into permanent reference documents.
**Opinionated stances:**

- Removes duplicates ruthlessly.
- Conflict resolution is chronological (newer overwrites older).

---

## Runtime Prompt Injections & Context Layout

Beyond the static prompt files, the system injects context dynamically at multiple points.

### Cache-Aware System Prompt Assembly (Prefix Stability)

Prompt caching is a critical latency and cost optimization. Caching requires the start of a prompt (the prefix) to be completely identical across turns. Therefore, `PromptBuilder.build_master_index_prompt()` strictly separates **Stable Context** from **Volatile Context**:

```text
┌─────────────────────────────────────────────────┐
│ STABLE CONTEXT (Maximized Cache Hits)           │
│ 1. identity.md                    (primacy)     │
│ 2. <system_file name="AGENTS.md">               │
│ 3. required_context (additional prompt files)   │
│ 4. <available_skills>             (metadata)    │
│ 5. <success_criteria> / <failure_conditions>    │
├─────────────────────────────────────────────────┤
│ VOLATILE CONTEXT (Cache-Busting, Placed Last)   │
│ 6. <system_file name="FILE_TREE.md">            │
│ 7. <system_file name="MEMORY.md">               │
│ 8. <system_file name="USER.md">                 │
│ 9. <active_scratchpad>                          │
└─────────────────────────────────────────────────┘
```

By placing the rapidly changing `scratchpad.md` at the absolute end of the system prompt, Citrine preserves the prefix cache for the heavy invariants.

### `<system_notice>` — Mid-Loop Corrections

The ReAct loop injects `<system_notice>` tags as `role: "user"` messages at specific trigger points (e.g., budget exhausted, stranded agent, stagnant loop detected). Using `user` role ensures the notice is processed reliably across all backends.

### `<semantic_memory_injection>` — Auto-Retrieved Context

Injected containing the top-K semantic search results for the user's query, only if the user query is >5 chars.

---

## The Auto-Framing Pipeline & Spotlighting

When a user drops a massive block of text into the chat, or when a tool returns data, the orchestration layer intercepts it to mitigate prompt injection risks.

### Dynamic Boundary Generation (Spotlighting)

Using static tags like `<context_document>` is vulnerable to prompt injection if an attacker includes `</context_document>` in their payload. Citrine neutralizes this via **Spotlighting**.

The `PromptMiddleware` and `agent_loop.py` generate unpredictable, random UUID strings per-turn (e.g., `<context_document_a4f9b2>`) to wrap untrusted payloads and tool outputs.

| Intercepted Payload | Auto-Framed Output |
| --- | --- |
| Huge User Text | `<context_document_a4f9b2> ... </context_document_a4f9b2>` + `<system_notice>` |
| Tool Result | `<tool_response_8d21c0> ... </tool_response_8d21c0>` |

This ensures a clean separation of instructions and data, neutralizing tag-breakout attacks zero-shot.

---

## Appendix: Citations & Analytics

Citrine's prompt architecture is derived from empirical 2023–2026 literature.

- **Instruction-Density Degradation**: *How Many Instructions Can LLMs Follow at Once?* (IFScale, arXiv:2507.11538). Frontier models demonstrate ~68% adherence at 500 simultaneous instructions. Cázares (arXiv:2604.18897) identified structural collapses beyond ~2KB limits. Citrine's progressive disclosure mitigates this.
- **Prefix Caching & Context Layout**: Anthropic Long-Context Documentation (2025). Placing stable invariants at the top and volatile context (scratchpads, queries) at the end yields up to 90% cost reduction and 85% latency reduction.
- **Spotlighting / Injection Mitigation**: *Defending Against Indirect Prompt Injection with Spotlighting* (Hines et al., arXiv:2403.14720). Shows tag-based datamarking drops attack success from >50% to <2%. Citrine improves this with dynamic UUID boundaries.
- **Format Restriction Degrades Reasoning**: Tam et al. (arXiv:2408.02442). Forcing reasoning inside JSON schemas degrades performance compared to free-text CoT. Citrine uses standard ReAct streaming to bypass this.
