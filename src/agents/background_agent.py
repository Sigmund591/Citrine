# Citrine v0.2.0
# src/agents/background_agent.py
# Version: 1
# Purpose: Abstract base class for all background LLM maintenance agents
#          (DreamLoop, WorkspaceWikiLoop). Centralises KernelAdapter setup,
#          tool-call parsing, and safety guards so each subclass only needs to
#          define its own prompt assembly, tool schemas, and output handlers.
# Owns: Shared KernelAdapter setup and tool-call extraction for background agents.
# Does NOT own: Active ReAct agent loops, prompt assembly, or concrete tool schemas.

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest


class BackgroundAgent:
    """Shared scaffolding for background maintenance agents.

    Responsibilities:
      - Single KernelAdapter instantiation (not one per subclass).
      - Reads model, max_output_tokens, and context_window from config once.
      - Provides ``_call_with_tools`` to send a prompt and get back a parsed
        list of ``{"name": str, "args": dict}`` dicts.
      - Provides ``_extract_tool_calls`` for standard tool_call parsing, which
        previously existed as identical boilerplate in DreamLoop and
        WorkspaceWikiLoop.

    Subclasses must:
      - Call ``super().__init__(workspace_root, install_dir)``.
      - Implement their own ``run()`` coroutine.
      - Define their own tool schemas and output dispatch logic.
    """

    def __init__(self, workspace_root: Path, install_dir: Path):
        self.workspace_root = workspace_root
        self.install_dir = install_dir
        self.memory_dir = workspace_root / ".citrine" / "memory"
        self.prompts_dir = install_dir / ".citrine" / "prompts"

        self.kernel = KernelAdapter()
        self.model: str = self.kernel.config["citrine_model"]
        self.max_output_tokens: int = self.kernel.config.get("max_output_tokens", 8192)
        self.context_window: int = self.kernel.config.get("context_window", 8192)

        # Subclasses may override the logger name via _logger_name.
        logger_name = getattr(self, "_logger_name", self.__class__.__name__.lower())
        self.logger = logging.getLogger(logger_name)

    def _attach_rotating_log(self, log_path: Path) -> None:
        """Convenience: attach a RotatingFileHandler to self.logger.

        Call from a subclass ``__init__`` if file-based telemetry is needed.
        """
        if not any(isinstance(h, RotatingFileHandler) for h in self.logger.handlers):
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                log_path, maxBytes=5 * 1024 * 1024, backupCount=1
            )
            self.logger.addHandler(handler)
            self.logger.setLevel(logging.INFO)

    def _extract_tool_calls(self, response) -> list[dict]:
        """Parse tool_calls from a KernelAdapter response.

        Returns a list of dicts with keys ``name`` and ``args``.  Handles both
        string-encoded and pre-parsed argument payloads.

        This replaces three identical copies of the same boilerplate that
        previously lived in DreamLoop.run, DreamLoop.run_librarian, and
        WorkspaceWikiLoop.run.
        """
        results = []
        if not (hasattr(response, "tool_calls") and response.tool_calls):
            return results

        for tc in response.tool_calls:
            try:
                name = tc.get("function", {}).get("name")
                args_raw = tc.get("function", {}).get("arguments", "{}")
                args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
                if name:
                    results.append({"name": name, "args": args})
            except Exception as exc:
                self.logger.error(f"Tool-call parse error: {exc}")

        return results

    async def _call_with_tools(
        self,
        prompt: str,
        tools: list[dict],
        *,
        enable_thinking: bool = False,
        temperature: float = 0.5,
    ) -> list[dict]:
        """Send *prompt* to the LLM with *tools*, return parsed tool calls.

        Returns a list of ``{"name": str, "args": dict}`` dicts (may be
        empty if the model produced no tool calls).
        """
        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.model,
            max_output_tokens=self.max_output_tokens,
            context_window=self.context_window,
            tools=tools,
            enable_thinking=enable_thinking,
            temperature=temperature,
        )
        response = await self.kernel.generate(request)
        return self._extract_tool_calls(response)
