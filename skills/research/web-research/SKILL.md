---
name: web-research
description: Use when internal training data is outdated, when encountering unfamiliar libraries or error codes, or when looking up external documentation.
allowed-tools: research_op
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  author: "Citrine Core"
  version: "1.0.0"
  citrine:
    tags: [search, research, documentation, browsing]
    related_skills: []
---

# Web Research Skill

## Overview

This skill provides structured patterns to search the internet and read external documentation safely and effectively. It allows the agent to retrieve current specifications, API details, and troubleshooting notes from the web.

## When to Use

Use this skill when:

- Internal training data is outdated or missing.
- Encountering unfamiliar libraries, APIs, or technologies.
- Looking up external documentation or technical specifications.
- Investigating specific error codes, issues, or stack traces on platforms like GitHub or StackOverflow.

Do not use this skill for:

- Exploring local files or symbols (use `code-intelligence` instead).
- Doing local command execution.

## Web Research Protocols

### 1. Web Search Pattern

- Use `research_op(action="search", query=...)` to find recent documentation, GitHub issues, or solutions.
- Prioritize official documentation sites and primary source materials.
- Once you have obtained the external knowledge, apply it to the local codebase using your file-system tools.

### 2. Reading External Documentation

- Use `research_op(action="fetch", urls=[url])` to retrieve the actual text content of web pages rather than relying on search snippets.

## Common Pitfalls

1. **Relying solely on search snippets**: Snippets are often incomplete or misleading. Always use `research_op` with action `fetch` on the full page content for key documentation.
2. **Copying outdated code examples**: The web contains many deprecated patterns. Verify API versions and compatibility against local requirements before using.

## Verification Checklist

- [ ] Queries constructed target specific official sources.
- [ ] Documentation read in full using `fetch_urls` where needed.
- [ ] Retrieved APIs/methods validated for compatibility with Python 3.11+.
