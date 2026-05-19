# Memory & Background Daemons

Citrine features a continuous-learning architecture that persists across sessions without bloating the active context window.

## The Dream Loop & Librarian

When the terminal is idle or a session reaches a specific turn threshold, the `IdleDaemon` triggers the `DreamLoop`.

1. **Orient:** The loop reads the active `INDEX.md` and `USER.md` profiles.
2. **Consolidate:** It reviews the transient session logs (`turns/`) and extracts actionable domain knowledge and tool workflows into `staging/` files.
3. **The Librarian:** Once a staging file reaches critical mass, the Librarian synthesizes it into a permanent, highly structured artifact in the `domain/` or `tools/` directories.

## Telemetry & Logging

Background tasks (like the Dream Loop) log their operational states and errors to `.log` files in the `.citrine/memory/` directory. The system utilizes Python's highly optimized, built-in `logging.handlers.RotatingFileHandler` to ensure thread safety and prevent disk bloat without relying on brittle custom file locks.
