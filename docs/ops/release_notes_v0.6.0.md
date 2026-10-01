# Citrine v0.6.0 Release Notes

Citrine 0.6.0 modularizes the monolithic runtime into a lightweight core engine with decoupled, independently installable sub-packages and optional extras.

---

## Highlights

- **Lean Core Footprint:** Stripped the base install from ~600MB+ down to ~45MB. Core installation (`pip install citrine`) now requires only 12 pure-python and essential packages (`pydantic`, `litellm`, `pyyaml`, `python-dotenv`, `rich`, `trafilatura`, `tiktoken`, `aiosqlite`, `ollama`, `ddgs`, `mcp`, `orjson`).
- **Decoupled Extras (`[project.optional-dependencies]`):**
  - `citrine[intelligence]`: High-performance AST indexing across 6 languages via `tree-sitter`.
  - `citrine[web]`: Browser interface, WebSockets streaming, and FastAPI server.
  - `citrine[tui]`: Interactive desktop terminal UI via Textual.
  - `citrine[voice]`: Local Kokoro TTS and Whisper STT.
  - `citrine[all]`: Unified meta-extra bundling all domain capabilities.
- **Runtime Availability Probes & Graceful Fallbacks:** Subsystems check capability availability via zero-import `importlib.util.find_spec` probes in `src.core.probes` (`is_ast_available`, `is_web_available`, `is_tui_available`). CLI entrypoints degrade gracefully with actionable installation notices instead of unhandled `ModuleNotFoundError` crashes.
- **Standardized Sub-Package Facades:** Every sub-package (`src.core`, `src.intelligence`, `src.tools`, `src.memory`, `src.agents`) now exposes an explicit `__all__` public facade, making Citrine embeddable as a modular library.
- **Lightweight CLI Entrypoint:** Refactored `main.py` into a thin CLI router with zero top-level heavy UI or server imports.

---

## Installation & Extras

```bash
# Minimal headless core runner
pip install citrine

# Add polyglot AST code intelligence
pip install "citrine[intelligence]"

# Add web server and React control plane
pip install "citrine[web]"

# Add Textual interactive terminal UI
pip install "citrine[tui]"

# Full installation with all capabilities
pip install "citrine[all]"
```

---

## Architecture Guardrails

- Enforced unidirectional layered DAG via `import-linter` (85 files, 223 dependencies, 0 contract violations).
- Added regression tests in `tests/core/test_packaging.py` to prevent heavy wheels from leaking back into core dependencies.
- Added regression tests in `tests/core/test_subpackage_facades.py` verifying all public API exports.
