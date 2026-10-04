---
name: user-profile
description: "Curate permanent user facts, workflow preferences, and persistent traits in USER.md."
allowed-tools: manage_user_profile
version: 1.1.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [user, profile, memory, preferences, persistence]
    related_skills: [session-recall]
---

# User Profile Skill

This skill provides authorization and guidelines for updating the persistent user profile stored in `.citrine/memory/USER.md`.

## When to Use

Load this skill when:

- The user explicitly instructs you to remember a personal preference, invariant, or persistent trait (e.g., "remember that I prefer uv over pip", "always use pytest for my tests").
- The user asks you to update, correct, or replace an existing fact in their profile.
- The user asks you to forget or remove a previously recorded profile fact.

> [!NOTE]
> Reading the user profile does NOT require this skill. The current `USER.md` content is already automatically injected into the system prompt at Turn 1 under `<system_file name="USER.md">`. Load this skill only when you need to **mutate** profile facts.

## Tools Unlocked

**`manage_user_profile(action="...", ...)`** — single tool with three actions:

1. `action="add"` — appends an enduring, concise fact or preference.
   - Example: `manage_user_profile(action="add", fact="User prefers pytest with verbose output.")`

2. `action="replace"` — replaces an existing fact matching `old_text` with `new_fact`.
   - Example: `manage_user_profile(action="replace", old_text="prefers pip", new_fact="User prefers uv for package management.")`

3. `action="remove"` — removes an obsolete fact matching `old_text`.
   - Example: `manage_user_profile(action="remove", old_text="prefers pip")`

## Rules of Engagement

1. **Enduring Facts Only**: Only record persistent traits, core project workflows, or stated user preferences. Do not log ephemeral session notes or scratchpads into `USER.md` — use `update_working_memory` for task-level notes.
2. **Atomic & Specific**: Each fact should be a single standalone sentence.
3. **Budget Awareness**: `USER.md` has an enforced character ceiling. When updating facts, prefer `action="replace"` or `action="remove"` over continuously adding new facts.

## Tool Documentation

To use the tool below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`manage_user_profile`**

- Description: Mutate the permanent user profile (USER.md). action='add' appends a new fact; action='replace' swaps an entry matched by old_text with new_fact; action='remove' deletes an entry matched by old_text. replace/remove reject ambiguous substring matches.
- Arguments:
  - `action` (string, required): `"add"`, `"replace"`, or `"remove"`.
  - `fact` (string, required for `add`): the new fact or preference.
  - `old_text` (string, required for `replace`/`remove`): substring uniquely matching the existing entry.
  - `new_fact` (string, required for `replace`): the replacement fact.
- Usage: `call_tool(name="manage_user_profile", arguments={"action": "add", "fact": "User prefers pytest for Python tests."})`
