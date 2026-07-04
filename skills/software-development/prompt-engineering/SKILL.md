---
name: prompt-engineering
description: "Prompt Engineering: Enforce Affirmative Redirection, Cache-Aware Layout, and Spotlighting."
version: 1.0.0
author: Citrine Core (adapted from Fable 5 Audit)
license: MIT
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [prompting, prompt-engineering, cache-aware, spotlighting, affirmative-redirection]
    related_skills: [writing-plans, software-development]
---

# Prompt Engineering Skill

## Overview

Design, verify, and maintain prompts for LLM-based agent environments. Focus strictly on structural enforcement, prefix stability (prompt caching), and affirmative redirection.

**Core Axiom:** Architecture, not prose, should enforce behavior. Eliminate the "Attention Tax" on models.

---

## Core Principles

### 1. Affirmative Redirection (No "Pink Elephants")
LLMs use additive attention mechanisms. Banning a concept (e.g., "Do not do X") activates the tokens for X. Always instruct what the model *should* do, rather than what it should *not* do.
- **Bad (Negative):** "Do not write test files."
- **Good (Affirmative):** "Confine file reads and writes exclusively to the `src/` directory."

### 2. State-Based Boundary Framing
When constraints are absolutely necessary, isolate them into explicit `<success_criteria>` and `<failure_conditions>` XML tags. This separates core logic from constraints, allowing the model to perform a self-check evaluation pass prior to output.

### 3. Cache-Aware Context Layout (Prefix Stability)
Prompt caching requires prefix stability. Always place stable, unchanging instructions at the beginning of the prompt and highly volatile data at the end.
- **Stable Prefix (First):** Identity, AGENTS.md constraints, core skills/tools, success/failure criteria.
- **Volatile Suffix (Last):** File contents, active scratchpads, conversation history, user query.

### 4. Spotlighting (Dynamic Delimiters)
Mitigate prompt injection from untrusted files or user uploads by wrapping data in dynamic, unpredictable tags using randomized markers (e.g., `<context_document_a4f9b2>`) generated per-turn. Never rely on static delimiters like `<document>`.

### 5. ReAct over Field-Order CoT
For interactive agent interfaces, rely on a standard ReAct loop where the model writes free-text thoughts *before* tool execution. Avoid forcing JSON-wrapped reasoning schemas (Field-Order CoT) as they degrade streaming performance and reasoning capacity.

---

## When to Design/Refactor Prompts

- **System Personas:** When adjusting core files like `.citrine/prompts/identity.md`.
- **Structured Tool schemas:** When modifying MCP tool signatures or descriptions (treating names and arguments as micro-prompts).
- **Task Prompts:** When writing workflows or instructions for subagents.

---

## Prompt Engineering Anti-Patterns

- **Subjective personification:** Adding "You are a friendly, witty helper" (wastes attention bandwidth).
- **Static delimiters:** Using static `<user_code>` tags for reading files (vulnerable to prompt injection tag-breakouts).
- **Cache-Busting Interleaving:** Putting the user's volatile query or a dynamic scratchpad at the very top of the system prompt (invalidates prompt caching for the entire prompt).
- **Over-Prompting:** Pleading with text prompts for behaviors that can easily be enforced via code (e.g., trying to write "stop generating" instead of setting `tools=None`).

---

## Verification Checklist

Before deploying prompt modifications:
- [ ] No negative constraints (no "Do not", "Never", "Avoid") are present in the instruction body.
- [ ] Behavioral bounds are strictly separated into `<success_criteria>` and `<failure_conditions>`.
- [ ] Volatile context (scratchpads, workspace trees, history) is appended at the absolute end of the prompt layout.
- [ ] Untrusted inputs (user text, tool results) are wrapped using randomized spotlighting delimiters.
- [ ] No formatting rules or persona-fluff are present in the system prompt.
