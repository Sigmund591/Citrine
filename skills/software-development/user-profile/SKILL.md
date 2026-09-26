---
name: user-profile
description: "Curate permanent user facts, workflow preferences, and persistent traits in USER.md."
allowed-tools: add_user_profile_fact replace_user_profile_fact remove_user_profile_fact
version: 1.0.0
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

1. **`add_user_profile_fact(fact="...")`**
   - Appends an enduring, concise fact or preference to the user profile.
   - Example: `add_user_profile_fact(fact="User prefers pytest with verbose output.")`

2. **`replace_user_profile_fact(old_text="...", new_fact="...")`**
   - Replaces an existing fact matching `old_text` with updated information.
   - Example: `replace_user_profile_fact(old_text="prefers pip", new_fact="User prefers uv for package management.")`

3. **`remove_user_profile_fact(old_text="...")`**
   - Removes an obsolete fact matching `old_text` from the profile.
   - Example: `remove_user_profile_fact(old_text="prefers pip")`

## Rules of Engagement

1. **Enduring Facts Only**: Only record persistent traits, core project workflows, or stated user preferences. Do not log ephemeral session notes or scratchpads into `USER.md` — use `update_working_memory` for task-level notes.
2. **Atomic & Specific**: Each fact should be a single standalone sentence.
3. **Budget Awareness**: `USER.md` has an enforced character ceiling. When updating facts, prefer `replace_user_profile_fact` or `remove_user_profile_fact` over continuously adding new facts.

## Tool Documentation

To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`add_user_profile_fact`**

- Description: Add a new permanent fact or preference to the user profile in USER.md.
- Arguments: `{"fact": "string"}`
- Usage: `call_tool(name="add_user_profile_fact", arguments={"fact": "User prefers pytest for Python tests."})`

**`replace_user_profile_fact`**

- Description: Replace an existing fact in the user profile matching old_text with new_fact.
- Arguments: `{"old_text": "string", "new_fact": "string"}`
- Usage: `call_tool(name="replace_user_profile_fact", arguments={"old_text": "prefers pip", "new_fact": "User prefers uv for package management."})`

**`remove_user_profile_fact`**

- Description: Remove an obsolete fact matching old_text from the user profile.
- Arguments: `{"old_text": "string"}`
- Usage: `call_tool(name="remove_user_profile_fact", arguments={"old_text": "prefers pip"})`
