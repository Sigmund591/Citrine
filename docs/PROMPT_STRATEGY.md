# Prompt Strategy & Stance

> Citrine's prompt philosophy — how system prompts are designed, why they're minimal, and the runtime injection taxonomy.

## Overview

Citrine's prompt strategy is built on a single axiom: **architecture, not prose, should enforce behavior.**

Most agent systems invest hundreds of lines in system prompts — elaborate personas, exhaustive rule lists, emotional instructions. Citrine inverts this. The system prompt is deliberately compressed (~44 lines), and the behaviors that matter are enforced structurally:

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

## The Attention Tax

Every instruction in a system prompt competes for the model's attention. Dense, behaviorally-heavy prompts create what Citrine calls the **Attention Tax** — the more rules you write, the less reliably the model follows any individual one.

This is especially true for smaller local models (7B–9B parameters), which are Citrine's primary target. A 9B model following 10 clear rules outperforms the same model trying to parse 50 nuanced guidelines.

Citrine's response: move rules out of prose and into code.

| Traditional Approach | Citrine Approach |
| --- | --- |
| "Please format your response as markdown" | `final_response` tool forces structured output |
| "Do not call more than 15 tools per turn" | Hard budget in ReAct loop removes tools from request |
| "Always check the memory index first" | `MEMORY.md` is injected automatically; no instruction needed |
| "Be careful with file paths" | `_resolve_path()` rejects bad paths at the tool level |
| "If you get stuck, try a different approach" | Stagnant loop detection injects a `<system_notice>` |
| "Don't fabricate function signatures" | `load_skill` unlocks tools; locked tools return explicit errors |

### The "Pink Elephant" (Affirmative Redirection)

A core tenet of the "Less is More" philosophy is avoiding the "Pink Elephant Paradox" (Ironic Process Theory). LLMs use additive attention mechanisms; when you tell a model "Do not do X", you heavily activate the tokens for X, forcing the model to expend compute to suppress it. 

Citrine avoids negative constraints ("Do not", "Never") in favor of **Affirmative Redirection**:
- **Weak (Negative):** "Do not log transient actions."
- **Strong (Affirmative):** "Record exclusively long-term traits and core skill levels."

### State-Based Framing (The Agentic Approach)

For complex behavioral bounds, Citrine leverages the fact that modern agentic models (like Gemma 4 and Qwen) are trained to optimize for success states rather than follow step-by-step micro-instructions.

Instead of pleading with the model not to do something within the main instruction body, Citrine isolates negative constraints into explicit `<failure_conditions>` and `<success_criteria>` XML blocks. This separates task logic from boundary enforcement, allowing the model's test-time compute to evaluate its own output against rigid failure states.

```xml
<success_criteria>
1. Only genuinely novel, high-impact insights are recorded.
2. Technical learnings are routed strictly to appropriate staging files.
</success_criteria>

<failure_conditions>
The turn is considered a FAILURE if the output exhibits any of the following:
- Duplications of existing memories.
- Empty updates via tool calls.
</failure_conditions>
```

---

## The Three Prompt Personas

Citrine has three distinct LLM-facing prompts, each optimized for a different cognitive mode:

### 1. The Agent — `identity.md`

**Location**: [`.citrine/prompts/identity.md`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/.citrine/prompts/identity.md)

**Purpose**: Core operating system for the interactive ReAct agent.

**Size**: 44 lines. Deliberately compressed.

**Structure** (XML sections for attention routing):

```text
<core_directives>       ← The single most important rule: evidentiary integrity
<memory_architecture>   ← How to navigate the memory system
<system_metadata>       ← How to read injected metadata
<system_workflow>       ← Skill discovery and tool constraints
```

**What it says** (the entire behavioral surface):

1. **Evidentiary Integrity** — No fabrication. Claims must trace to tool evidence. Unobserved directories are unobserved, not empty.
2. **Memory Navigation** — Consult `MEMORY.md` first, read only what you need, use `session_manager` for recall, use `remember_fact` for persistence.
3. **Time/Turn Awareness** — Read the `[Metadata: Time=... | Turn=X]` prefix. Don't run tools to check the time.
4. **Skill Unlocking** — Discover via the injected `<available_skills>` block, unlock with `load_skill`. Don't guess signatures.
5. **Tool Budget** — Soft limit: 15. Old outputs drop. Proceed sequentially.

**What it doesn't say** (by design):

- No persona name or personality traits.
- No "you are a helpful assistant" preamble.
- No output formatting instructions (handled by `final_response`).
- No error handling rules (handled by `<system_notice>` injections).
- No safety/alignment instructions (handled by tool security layer).
- No "think step by step" (handled by `enable_thinking` kwarg).

### 2. The Dreamer — `dream.md`

**Location**: [`.citrine/prompts/dream.md`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/.citrine/prompts/dream.md)

**Purpose**: Background consolidation daemon — synthesize session logs into durable knowledge.

**Size**: 62 lines. More detailed because the Dreamer runs unsupervised.

**Structure** (four phases):

```text
<background_state>         ← Task description: extract NEW insights, don't duplicate
<orient_and_consolidate>   ← Read existing memories, analyze user behavior
<categorize>               ← Route learnings: TOOL / DOMAIN / WORKFLOWS / ANTI-PATTERNS
<prune_and_rebuild>        ← Hard caps: USER.md 200 lines, staging files 100 lines
<output_constraints>       ← Use append_user_profile, not update; think before writing
```

**Opinionated stances:**

- **USER.md is NOT an event log.** The prompt explicitly says: "Do NOT treat USER.md as an event log, history tracker, or scratchpad. Do not log transient actions like 'User asked about X'." Only persistent psychological traits, skill levels, and permanent preferences.

- **Anti-patterns get special treatment.** If a tool, approach, or assumption failed, the Dreamer must explicitly record *why* it failed and what the correct approach is. These go into the relevant staging file as "Gotcha" or "Anti-Pattern" entries.

- **Epistemological self-correction.** When two staging entries contradict, the chronologically later one wins. The older one is discarded.

- **Append-first, don't rewrite.** The prompt instructs: "Do NOT re-emit the current state if there is nothing new to add. Just output your reasoning and terminate without calling tools."

### 3. The Librarian — `librarian.md`

**Location**: [`.citrine/prompts/librarian.md`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/.citrine/prompts/librarian.md)

**Purpose**: Adversarial editor — forge staging files into permanent reference documents.

**Size**: 61 lines. The most prescriptive prompt.

**Structure:**

```text
<role>              ← Task: restructure staging → permanent artifacts
<task>              ← Process each file: read, decide destination, synthesize
<decision_rules>    ← domain vs tools vs workflows classification
<quality_rules>     ← No filler, short declarative sentences, epistemological correction
<output_format>     ← Use promote_memory_artifact tool with naming conventions
```

**Opinionated stances:**

- **"Adversarial editor"** — The frontmatter literally calls it this. The Librarian is not meant to be nice to the raw material. It removes duplicates "ruthlessly," strips session-specific context, and discards superseded information.

- **Quality rules are explicit:**
  - No filler — every sentence must convey non-inferable information.
  - Short, declarative sentences. No passive voice.
  - Max `###` heading depth.
  - Bullets for gotchas, numbered lists only for strict sequences.
  - No "last updated" dates — the file system handles that.

- **Conflict resolution is chronological** — If notes A and B contradict, and B was written later, B is truth. A is discarded. No "both might be valid" hedging.

---

## Runtime Prompt Injections

Beyond the static prompt files, the system injects context dynamically at multiple points:

### System Prompt Assembly (Per-Turn)

Assembled by `PromptBuilder.build_master_index_prompt()` in this order:

```text
┌─────────────────────────────────────────────────┐
│ 1. identity.md                    (primacy)     │
│ 2. <system_file name="FILE_TREE.md">            │
│ 3. <system_file name="MEMORY.md">               │
│ 4. <system_file name="USER.md">                 │
│ 5. <system_file name="AGENTS.md">               │
│ 6. <active_scratchpad>                          │
│ 7. required_context (additional prompt files)    │
│ 8. <available_skills>              (auto-injected)│
│ 9. <success_criteria> / <failure_conditions>    │
│ 10. <system_time>                               │
│ 11. <semantic_memory_injection>    (recency)    │
│ 12. <system_notice> scratchpad reminder         │
└─────────────────────────────────────────────────┘
```

Each injected file is wrapped in `<system_file name="...">` XML tags. The order exploits both primacy bias (identity comes first) and recency bias (stop rules and semantic memory come last).

### `<stop_rules>` — The Behavioral Boundaries

Injected at the end of every system prompt, close to the most recent content:

```text
<stop_rules>
- Stop when complete: Once satisfied, use `final_response`. Do not output text directly.
- Do not read tests blindly: Unless asked explicitly.
- Fail fast: If a tool fails twice, ask the user.
- Scope limitation: Limit exploration to `src/` unless instructed otherwise.
- Answer directly: Make your best guess if config is ambiguous.
</stop_rules>
```

These are placed at the end because they're behavioral constraints — they need recency to be reliably followed.

### `<system_notice>` — Mid-Loop Corrections

The ReAct loop injects `<system_notice>` tags as `role: "user"` messages at specific trigger points:

| Trigger | Notice Content |
| --- | --- |
| **Budget exhausted** | "ABSOLUTE TOOL BUDGET OR MAX ITERATIONS REACHED. You may NOT call any more tools." |
| **Stranded agent** (empty output) | "You did not output any tool calls or text. If you need info, use a tool now. If done, use `final_response`." |
| **Stranded + budget blown** | "FAILED TO PROGRESS: ABSOLUTE TOOL BUDGET EXCEEDED. You MUST output a final response NOW." |
| **Tool execution failed** | "TOOL EXECUTION FAILED. Think carefully about WHY. If typo, correct arguments. If wrong approach, try different strategy." |
| **Stagnant loop detected** | "STAGNANT LOOP DETECTED: You executed the exact same tools with the same results X times. Rethink your approach." |
| **Output too large** | "OUTPUT TOO LARGE: Full output (N chars) saved to {path}. Use grep/search or read specific line ranges." |
| **Scratchpad reminder** | "You have a live scratchpad. Use `update_scratchpad` to track what you're working on." |

> [!IMPORTANT]
> All `<system_notice>` injections use `role: "user"`, not `role: "system"`. This is deliberate. Most local models (especially Ollama-hosted) don't support multi-turn `system` messages. Using `user` role ensures the notice is processed reliably across all backends.

### `[Metadata: Time=... | Turn=X]` — The SPITEFUL PATCH

Every user and tool message gets a metadata prefix injected by `PromptMiddleware.format_request()`:

```text
[Metadata: Time=2026-07-02 18:15:32 | Turn=3]
Fix the memory system so it doesn't lose data on crash.
```

This exists because `identity.md` has *always* told the model to "read the `[Metadata: Time=... | Turn=X]` prefix," but the injection was originally missing. The code comment calls it the "SPITEFUL PATCH" — it fixes a gap where the system prompt referenced metadata that didn't exist.

### `<semantic_memory_injection>` — Auto-Retrieved Context

Injected at the end of the system prompt (after `<system_time>`), containing the top-K semantic search results for the user's query:

```xml
<semantic_memory_injection>
=== SEMANTIC SEARCH RESULTS FOR: 'fix memory crash' ===
[1] src/memory/memory_scribe.py (Line 45) [Distance: 0.234]
  class MemoryScribe in memory_scribe.py: Manages writes...
</semantic_memory_injection>
```

Only injected if:

- The user's query is longer than 5 characters.
- The semantic manager is available.
- The search returned valid results (not an error or "No results").

---

### The Auto-Framing Pipeline (Prompt Middleware)

When a user drops a massive block of text or a document into the chat, the orchestration layer intercepts it before it ever reaches the LLM.

#### 1. The Threshold Trigger

The system monitors the input payload. If the user's input exceeds a certain limit (e.g., >2,000 tokens), the system flags it not as a conversational turn, but as a **Data Payload**.

#### 2. Auto-Structuring (The XML Wrapper)

The system parses the raw text and automatically injects structural boundaries. If it is a flat text file, it wraps it in `<document>` tags. If the system has a parser (like a PDF reader), it will automatically inject semantic markers, converting raw text into something the LLM's attention heads can easily track:

```xml
<document source="user_upload.pdf">
  <page id="1">...</page>
  <page id="2">...</page>
</document>
```

#### 3. Dynamic Bookending (Solving the U-Curve)

The system then programmatically constructs the final prompt sent to the LLM, enforcing the Primacy/Recency optimization without the user having to do it.

| What the User Types | What the System Sends to the LLM |
| --- | --- |
| **"Summarize this 50-page report for me: [Massive Text Block]"** | **1. System Injection (Primacy):** `<system_role> You are an expert analyst... </system_role>` |
|  | **2. Auto-Wrapped Payload:** `<context_document> [Massive Text Block] </context_document>` |
|  | **3. The User's Command (Recency):** `<task> Summarize the <context_document> above... </task>` |

#### Why This is the Gold Standard

By treating oversized prompts as intercepted documents, you achieve three massive architectural wins:

1. **Zero-Shot Vulnerability Mitigation:** By wrapping the user's raw text in `<document>` tags systemically, you neutralize unintentional prompt injections. The LLM is explicitly told by the system layer that anything inside the `<document>` tags is passive data, not executable instructions.
2. **Enforced Hygiene:** It forces a clean separation of instructions and data. The model doesn't have to guess where the user's messy instructions end and the document begins.
3. **User Abstraction:** The user gets to interact naturally ("Here's a huge file, do X"), while the LLM receives a perfectly formatted, XML-compliant, U-curve-optimized prompt.

This middleware approach bakes the prompt engineering into the application's ingestion code, not the user's chat box. In Citrine, this is handled by the `PromptMiddleware` class in [`src/agents/middleware.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/middleware.py).

---

## The Murmurs System

**Location**: [`.citrine/murmurs.yaml`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/.citrine/murmurs.yaml)

Murmurs are Citrine's ambient idle thoughts — pre-written messages displayed in the TUI when the user hasn't typed anything for a while. They are *not* LLM-generated.

### Configuration

```yaml
murmurs:
  enabled: true
  tts: false          # Speak murmurs aloud?
  check_interval: 60  # Seconds between timer checks
  idle_threshold: 180  # Seconds of UI silence before triggering
```

### Design Philosophy

Murmurs serve three functions:

1. **System presence indicator** — The user knows the TUI is alive and running, not frozen.
2. **Personality without prompt tax** — Character and humor come from pre-written static text, not from LLM persona instructions that eat attention budget.
3. **Thematic cohesion** — The murmurs reference alchemy, Kabbalah, hardware specs, and poetry, reinforcing the project's symbolic naming without burdening the working agent with any of this.

The murmurs are organized by symbol prefix:

| Symbol | Category | Example |
| --- | --- | --- |
| `✦` | Alchemical/philosophical | "Calcination cycle complete. Standing by to dissolve weak logic..." |
| `⚙` | System/operational | "An empty input buffer. Fascinating. Is this minimalist architecture, or programmer's block?" |
| `⚡` | Hardware/technical | "VRAM allocation is stable at 11GB. Eleven gigabytes sitting entirely unchallenged." |
| `✿` | Poetry/whimsical | "Citrine, Citrine, glowing bright / In the screen's soft, amber light..." |

> [!NOTE]
> The murmurs are loaded from a YAML file, not embedded in code. Users can add, remove, or modify them without touching any Python. The TTS flag controls whether murmurs are spoken aloud via the TTS engine.

---

## XML Tag Conventions

Citrine uses XML tags extensively for structural boundaries in prompts. The conventions are consistent:

| Tag | Used In | Purpose |
| --- | --- | --- |
| `<system_file name="...">` | Prompt builder | Wraps injected context files |
| `<system_notice>` | ReAct loop | Runtime corrections and warnings |
| `<system_time>` | Prompt builder | Current timestamp |
| `<stop_rules>` | Prompt builder | Behavioral boundaries |
| `<active_scratchpad>` | Prompt builder | Session to-do list |
| `<semantic_memory_injection>` | Execute turn | Auto-retrieved memory context |
| `<core_directives>` | identity.md | Core behavioral rules |
| `<memory_architecture>` | identity.md | Memory navigation guide |
| `<system_metadata>` | identity.md | Metadata format instructions |
| `<system_workflow>` | identity.md | Skill/tool workflow |
| `<tool_response>` | ReAct loop | Tool result wrapper |
| `<available_skills>` | Auto-Injected | Skill index |
| `<background_state>` | dream.md | Dreamer task description |
| `<orient_and_consolidate>` | dream.md | Phase 1 instructions |
| `<categorize>` | dream.md | Phase 2 classification rules |
| `<prune_and_rebuild>` | dream.md | Phase 3 cap enforcement |
| `<output_constraints>` | dream.md | Phase 4 output rules |
| `<role>` | librarian.md | Librarian task description |
| `<task>` | librarian.md | Processing instructions |
| `<decision_rules>` | librarian.md | Destination classification |
| `<quality_rules>` | librarian.md | Artifact quality standards |
| `<output_format>` | librarian.md | Tool call format |

**Why XML?**

1. **Clear boundaries** — Models reliably respect `<tag>...</tag>` boundaries. Content doesn't bleed between sections.
2. **Parseable** — The streaming handler and tool interceptor can search for XML tags programmatically.
3. **Nesting** — Unlike markdown headers, XML naturally nests (`<system_file>` inside the system prompt, `<tool_response>` inside user messages).
4. **Model familiarity** — Training data is full of XML/HTML. Models handle it better than custom delimiters like `===` or `---`.

---

## Design Decisions & Rationale

### Why `identity.md` has no persona

Persona instructions ("You are Citrine, a helpful and witty assistant...") consume attention in every single generation. For a 9B local model, that's a meaningful fraction of the context window being spent on instructions the model can't reliably follow anyway.

Citrine's identity comes from:

- The murmurs (ambient personality, zero prompt cost).
- The `USER.md` profile (adaptive, not static).
- The codebase itself (naming conventions, comments, architecture).

### Why three separate prompts instead of one

Each prompt is optimized for its cognitive mode:

- **The Agent** needs to be fast and functional. Short prompt, low temperature.
- **The Dreamer** needs to synthesize. Longer prompt with explicit routing rules, higher temperature, thinking enabled.
- **The Librarian** needs to be adversarial. Prescriptive quality rules, strict output format.

A single mega-prompt would force every LLM call to parse instructions irrelevant to its current task.

### Why `<system_notice>` uses `role: "user"`

The MCP protocol and many local model APIs only support a single `system` message at the conversation start. Runtime corrections need to appear mid-conversation, which means they must use `user` or `assistant` role. `user` was chosen because:

1. Models treat `user` messages with higher attention than `assistant` messages.
2. The `<system_notice>` XML tag clearly distinguishes it from actual user input.
3. It works universally — every backend supports `user` messages anywhere in the conversation.

### Why frontmatter is stripped from injected files

All prompt files use YAML frontmatter for metadata (`name`, `version`, `purpose`). The `PromptBuilder` strips this before injection because:

1. The frontmatter is for humans and tooling, not for the model.
2. It wastes tokens on metadata the model can't act on.
3. Different files have different frontmatter schemas, creating noise.

### Why the scratchpad is both injected and reminded

The scratchpad content is injected via `<active_scratchpad>` in the system prompt, AND the agent is reminded about it via a `<system_notice>` at `run_loop` start. This dual injection exists because:

1. The `<active_scratchpad>` shows the current state (what's on the pad).
2. The `<system_notice>` tells the agent to *update* it (behavioral nudge).

Without the reminder, agents tend to read the scratchpad but never update it.
