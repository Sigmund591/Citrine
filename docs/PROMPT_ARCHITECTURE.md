# The Layered Prompt Architecture Framework (2026)

> Citrine's prompt philosophy — how system prompts are designed, why they're minimal, and the runtime injection taxonomy.

## Overview: Architecture, Not Prose

Citrine's Prompt Architecture is built on a single axiom: **architecture, not prose, should enforce behavior.**

Most agent systems invest hundreds of lines in system prompts — elaborate personas, exhaustive rule lists, emotional instructions. Citrine inverts this. The system prompt is deliberately compressed, and the behaviors that matter are enforced structurally:

| Behavior | Enforced By | Not By |
| --- | --- | --- |
| "Don't call tools after budget" | `tools=None` in `KernelRequest` | Prompt text saying "please stop" |
| "Don't read your own system prompt" | `_is_system_prompt()` check in file tools | A rule in the system prompt |
| "Enforcing final response format" | `final_answer` JSON schema format attractor | A directive to "summarize your results" |
| "Don't repeat stale tool calls" | Signature-based loop detection | Instructions to "vary your approach" |
| "Don't escape the workspace" | `_resolve_path()` security check | A "stay in workspace" instruction |

The prompt tells the model *what* it can do. The architecture ensures it *can't* do what it shouldn't. This aligns with the "Less is More" principle from `AGENTS.md`.

To systematize this, Citrine implements the **Layered Prompt Architecture Framework (L0–L6)**. This structure establishes clear vertical dependencies, where each layer consumes the guarantees of the layer beneath it.

```text
[L6 Assurance] -> Eval, Optimization (DSPy), Guardrails
  [L5 Composition] -> Core Harness, Dynamic Skill Loading (SKILL.md)
    [L4 Action Interface] -> Schema Prompting, MCP, Tool Selection Curation
      [L3 Reasoning Orchestration] -> Latent Thinking Control, Field-Order CoT
        [L2 Instruction Design] -> Structural Delimiters, Affirmative Redirection
          [L1 Context Layout & Economics] -> Cache breakpoints, Position Bias, RAG
            [L0 Decoding & Sampling Control] -> Constrained Grammars, Logit Processors
```

---

## L0 — Decoding & Sampling Control

The foundational layer. This layer manages the token probability distribution directly at the engine level before linguistic instructions are parsed.

* **Grammar-Constrained Decoding:** Bypasses text-based formatting entirely. Utilizing engine-level constraints (e.g., Outlines, JSON Schema enforcement) to algorithmically guarantee 100% syntactic compliance. (Currently not implemented)
* **Assistant Turn Prefilling:** Setting the initial tokens of the model's response sequence (e.g., forcing `{` or specific open tags). This directly alters the conditioning prefix of the autoregressive distribution, zeroing out introductory filler by construction. (Currently not implemented)
* **Sampling Parameterization:** Tuning `min_p` and `temperature` dynamically based on task type.

---

## L1 — Context Layout & Economics

This layer manages how tokens are positioned to balance financial cost, processing latency, and empirical attention constraints.

### Cache-Aware System Prompt Assembly (Prefix Stability)

Prompt caching is a critical latency and cost optimization. In Citrine, `PromptBuilder.build_master_index_prompt()` strictly separates **Stable Context** from **Volatile Context**:

```text
┌────────────────────────────────────────────────────────────────────────┐
│ STABLE CONTEXT (Maximized Prefix Cache Hits)                           │
│ 1. identity.md                             (primacy)                   │
│ 2. required_context                        (additional prompt files)   │
│ 3. <success_criteria> / <failure_conditions>                           │
│    (from os_prompts_config.yaml, with hard-coded terminal fallback)    │
├────────────────────────────────────────────────────────────────────────┤
│ VOLATILE CONTEXT (Frequently Mutated, Placed at the Tail End)          │
│ 4. <system_file name="FILE_TREE.md">       (omitted in /chat mode)     │
│ 5. <system_file name="MEMORY.md">          (curated memory index)      │
│ 6. <system_file name="USER.md">            (curated user profile)      │
│ 7. <environment>                           (dynamic runtime YAML)      │
│ 8. <mode>                                  (mode_chat / mode_plan)     │
└────────────────────────────────────────────────────────────────────────┘
```

By placing the frequently changing `<environment>` block and mode blocks at the absolute end, Citrine preserves the prefix cache for the heavy invariants.

Prompt configurations and mode definitions live in [`.citrine/prompts/os_prompts_config.yaml`](.citrine/prompts/os_prompts_config.yaml). Success criteria carries the terminal-contract guarantee (the model must be explicitly instructed to use `final_answer`), so `PromptBuilder` provides hard-coded fallbacks (`_DEFAULT_SUCCESS_CRITERIA` and `_DEFAULT_SUCCESS_CRITERIA_CHAT`) if `os_prompts_config.yaml` is missing or unreadable (see `tests/kernel/test_terminal_contract.py`). All other components are optional and gracefully omitted if their files cannot be read.

### Context Compaction & Dynamic Retrieval

* **Positional Mitigation:** Accounting for causal masking ("Lost in the Middle") by placing large payloads in the middle trough, while keeping execution tasks at the end.

---

## L2 — Instruction Design

The layer where structural text choices are engineered.

* **Affirmative Redirection (The "Pink Elephant"):** Citrine avoids negative constraints ("Do not", "Never"). LLMs use additive attention; telling a model "Do not do X" activates tokens for X.
  * *Weak:* "Do not log transient actions."
  * *Strong:* "Record exclusively long-term traits."
* **Instruction-Density Budgeting:** Avoid hitting empirical saturation regions where instruction-following degrades nonlinearly (reasoning models exhibit threshold decay). We call this the **Attention Tax**.
* **State-Based Framing:** Isolating logic into specific bounds (e.g., `<success_criteria>` and `<failure_conditions>`), separating task logic from boundary enforcement.
* **Hyper-Dense Prefix Lists:** Internal markdown headers (`##`, `###`) inside XML tag boundaries are strictly forbidden. Instructions are compressed into dense, prefix-labeled bullet points (e.g., `- Context Management:`). This eliminates narrative bleed and maximizes token density.
* **Structural Markup:** Using distinct markup boundaries (XML for Anthropic, Markdown for open-weight) to separate instructions from untrusted text spans.

---

## L3 — Reasoning Orchestration

The layer responsible for managing test-time compute. The architecture splits based on model class.

| Model Class | Strategy | Operational Mechanism |
| --- | --- | --- |
| **Native Reasoning Models** *(o-series, DeepSeek-R1)* | Outcome-Spec / Budget Control | Allow the model to think using discrete token-based CoT in a separate, hidden reasoning channel. Enforce constraints purely via goal state. |
| **Standard Text Models** *(SLMs, Legacy)* | Field-Order CoT & Trace Injection | Force pre-computation by ordering fields in JSON (e.g., `rationale` before `decision`), creating an in-context scratchpad. |

* **ReAct Streaming vs. Field-Order CoT:** Citrine deliberately rejects forced JSON rationale for standard flows in favor of a standard **ReAct Loop** (allowing free-text thoughts *before* tool structured outputs). This avoids JSON-streaming UX nightmares and preserves optimal reasoning.
* **Terminal Format Attractor:** Plain-text termination is unreliable for reasoning models (e.g., DeepSeek R1, QwQ), which often trap their final answers inside `<think>` blocks and stop generating. We mandate the use of the `final_answer` tool because the structural JSON syntax physically pulls the model out of the think channel.

---

## L4 — Action Interface

This layer governs how an agent's text generation securely binds to external tool execution environments.

* **Schema Prompting:** Tool parameter names and descriptions are highly sensitive micro-prompts. Field names like `customer_full_name` anchor generation better than `cust_nm`.
* **Enum Restraints:** Using strict Enums converts wide-open generation tasks into predictable classification choices.
* **Tool-Set Curation:** Restricting the active directory of visible tool schemas prevents choice-paralysis.

---

## L5 — Agent & System Composition

The layer that orchestrates multi-turn, multi-step execution flows using modular configuration units.

### The Prompt Persona

Citrine defines a single interactive persona:

1. **The Agent — `identity.md`**
   * Core operating system for the interactive ReAct agent.
   * **Structure**:

     ```text
     <role>                  ← Identity, objective, and terminal TUI environment definition
     <context>               ← System boundaries: AGENTS.md, FILE_TREE.md, MEMORY.md, USER.md, artifact paths
     <instructions>          ← Operational protocols:
       <execution_guidelines>  ← Evidentiary tool reliance, web_search for fresh APIs, direct response, final_answer contract
       <resource_management>   ← 15-tool soft limit, plan tool for complex work, [Cleared] stub awareness
       <working_memory>        ← Multi-step hypothesis and scratch tracking between tool calls
       <skills>                ← Progressive disclosure flow (list_skills → load_skill)
       <temporal_grounding>    ← <environment> anchor and <execution_metrics> elapsed timing
       <output_format>         ← final_answer output delivery and next_steps structure with few-shot example
     ```

### Execution Flow Components

* **Progressive Disclosure (`SKILL.md`):** Skill capabilities are never passively injected into the system prompt. The agent actively discovers available skills using `list_skills` (returns name + description only, from `.citrine/workspace.yaml`) and invokes `load_skill` to inject heavy playbook instructions only when needed. This eliminates the Attention Tax of listing every skill every turn.
* **Mid-Loop Corrections (`<system_notice>`):** The ReAct loop injects `<system_notice>` tags as `role: "user"` messages at trigger points (e.g., budget exhausted, stranded agent). The `user` role ensures reliable processing.
* **Compaction Economics (L1×L5 Conflict):** Context compaction is an L5 survival mechanism but invalidates the L1 prefix cache. In continuous loops, compaction frequency is a strict cost/quality tradeoff dependent on the serving stack (RadixAttention vs TTL).

---

## L6 — Assurance & Security

The operational shield. This layer validates runtime stability and neutralizes adversarial payloads.

### Request Projection Boundaries

`SessionLog.to_request()` is the boundary between durable session events and the backend payload. It applies the same static XML delimiters on every iteration so the model can distinguish system notices, large user-supplied documents, and tool results without introducing per-turn tag formats.

| Event or payload | Request representation | Constraint |
| --- | --- | --- |
| Notice | `<system_notice>...</system_notice>` in a user-role message | Notices remain separate `TurnEvent` records and are not stored as user goals. |
| Large user payload | `<context_document>...</context_document>` followed by a notice | Applied only when the estimated message size exceeds `agent.payload_token_threshold` and the content is not already framed. |
| Working memory | `<working_memory>...</working_memory>` in system prompt | Re-injected on every ReAct iteration from active session's `working_memory.md` to reflect running hypotheses and findings. |
| Tool result | `<execution_metrics ... />\n<tool_result>...</tool_result>` in a tool-role message | The tool name and `tool_call_id` remain on the message. The metrics tag contains elapsed execution time and historical turn number. |
| Environment Anchor | `<environment>...</environment>` placed at the tail end of the system prompt | Contains `current_time` (timezone-aware), `time_since_last_activity` (humanized idle gap), token utilization metrics, active backend/model, unlocked skills, and git working tree status in YAML injected directly in-memory to ground the LLM without per-message calculation. Placed at the tail end to preserve the prefix cache. |

This is a formatting and provenance boundary, not a claim that XML alone prevents prompt injection. The implementation does not generate randomized tag names or expose a `PromptMiddleware` component.

### Additional Security Perimeters

* **Evaluation & Observability:** Building robust eval harnesses (e.g., LLM-as-a-judge), tracing, and prompt versioning.
* **Defense-in-Depth Injection Mitigation:** Utilizing Spotlighting paired with **Model-Side Instruction Hierarchy** (system > developer > user precedence).
* **Trust-Boundary Isolation:** Architectural separation (e.g., unprivileged parsers reading untrusted data).
* **Optimization Pipelines:** Treating prompts as compiled software artifacts (DSPy, GEPA).

---

## Appendix A: Speculative Folklore

The following techniques from older taxonomies are unsupported by published quantitative evidence or mechanistically incoherent. Preserved strictly as anti-patterns to avoid without rigorous localized testing:

* **Parameter Size Anchoring:** Prompting the model with statements like "You are a 70B parameter model." (Mechanistically incoherent; any effects are generic high-quality register priming).
* **Distillation Lensing:** Prompting a smaller local model to "emulate Claude Sonnet". (Efficacy requires exact training distribution matches and silently breaks on updates).

## Appendix B: Citations & Analytics

* **Instruction-Density Degradation**: *How Many Instructions Can LLMs Follow at Once?* (IFScale, arXiv:2507.11538). Frontier models demonstrate ~68% adherence at 500 simultaneous instructions.
* **Prefix Caching & Context Layout**: Anthropic Long-Context Documentation (2025). Yields up to 90% cost reduction.
* **Spotlighting / Injection Mitigation**: *Defending Against Indirect Prompt Injection with Spotlighting* (Hines et al., arXiv:2403.14720).
* **Format Restriction Degrades Reasoning**: Tam et al. (arXiv:2408.02442). Forcing reasoning inside JSON schemas degrades performance compared to free-text CoT.
