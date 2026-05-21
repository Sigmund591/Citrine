---
name: web-research
description: >-
  Use when internal training data is outdated, when encountering unfamiliar libraries or error codes, or when looking up external documentation.
allowed-tools: web_search fetch_url
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
metadata:
  author: "Citrine Core"
  version: "1.0.0"
---

# Web Research Skill

This skill provides structured patterns to search the internet and read external documentation.

## Instructions

1. **Web Search Pattern**:
   - Use `web_search(query)` to find recent documentation, GitHub issues, or StackOverflow solutions.
   - Prioritize official documentation.
   - Once you have the external knowledge, apply it to the local codebase using your file-system tools.
   
2. **Reading External Documentation**:
   - Use `fetch_url(url)` to retrieve the actual text content of web pages rather than relying on search snippets.
