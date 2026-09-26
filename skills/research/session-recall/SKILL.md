---
name: session-recall
description: "Excavate past conversation history, prior turn transcripts, plans, and session artifacts via FTS5 search."
allowed-tools: list_past_sessions read_past_session search_past_sessions
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [memory, history, sessions, search, fts5, recall]
    related_skills: [user-profile, writing-plans]
---

# Session Recall Skill

This skill unlocks episodic excavation tools for querying past conversations, transcripts, plans, and artifacts across previous Citrine sessions.

## When to Use

Load this skill when:

- The user asks about something discussed or decided in a previous session (e.g., "what did we do yesterday?", "how did we configure X in our last conversation?").
- You need to locate historical artifacts, architecture decisions, or implementation plans from prior sessions.
- You need to resume or reference a specific past session by ID or chronological offset.

## Tools Unlocked

1. **`search_past_sessions(query="...")`**
   - Fast full-text keyword search across past turns using SQLite FTS5.
   - Returns matched turn IDs, timestamps, and contextual snippets.
   - Example: `search_past_sessions(query="FastAPI websocket")`

2. **`list_past_sessions(limit=10)`**
   - Lists recent past session IDs, turn counts, and prompt titles in reverse chronological order.
   - Always blind to the currently active session.
   - Example: `list_past_sessions(limit=5)`

3. **`read_past_session(offset=1, session_id="")`**
   - Retrieves full conversational history, plan summary, and artifact metadata for a specific session.
   - Use `offset=1` to read the immediately preceding session, or pass a specific `session_id` (e.g. `session_id="20260907_120000"`).

## Rules of Engagement

1. **Search First**: When looking for specific topics or keywords, use `search_past_sessions` before dumping entire sessions with `read_past_session`.
2. **Targeted Reading**: If the session ID is already known from `search_past_sessions` or `list_past_sessions`, pass `session_id` directly to `read_past_session`.
3. **Session Blindness**: These tools only inspect past sessions stored on disk; the current live session history is already in your active conversational context.

## Tool Documentation

To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`search_past_sessions`**

- Description: Search past sessions for relevant context via SQLite FTS5 full-text search.
- Arguments: `{"query": "string", "limit": "integer (optional, default 5)"}`
- Usage: `call_tool(name="search_past_sessions", arguments={"query": "FastAPI websocket", "limit": 5})`

**`list_past_sessions`**

- Description: List past chat sessions in reverse chronological order.
- Arguments: `{"limit": "integer (optional, default 10)", "offset": "integer (optional, default 0)"}`
- Usage: `call_tool(name="list_past_sessions", arguments={"limit": 5, "offset": 0})`

**`read_past_session`**

- Description: Read a past chat session transcript, plan summary, and artifact metadata.
- Arguments: `{"session_id": "string (optional)", "offset": "integer (optional, default 0)"}`
- Usage: `call_tool(name="read_past_session", arguments={"session_id": "20260907_120000"})`
