# Citrine
# src/core/boot.py
# Purpose: Initialize environmental settings, mute audio drivers, and sanitize loggers.
#          Single source of truth for voice dependency detection (`is_stt_available()`).

import ctypes
import importlib.util
import logging
import os
import sys
import warnings
from pathlib import Path

_c_error_handler = None


def is_stt_available() -> bool:
    """Check if RealtimeSTT voice dependencies are installed without importing them."""
    return importlib.util.find_spec("RealtimeSTT") is not None

def setup_environment(runtime: str = "tui"):
    """
    Initializes environment variables, mutes ALSA error logs, suppresses noisy library
    warnings, configures root logging, and sanitizes third-party log output.
    """
    # Set model cost maps for LiteLLM
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

    # Load environmental variables
    from dotenv import load_dotenv
    load_dotenv()

    # Mute ALSA C-level errors so they don't corrupt the TUI display
    global _c_error_handler
    try:
        ERROR_HANDLER_FUNC = ctypes.CFUNCTYPE(
            None,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
        )

        def py_error_handler(filename, line, function, _err, _fmt):
            pass

        _c_error_handler = ERROR_HANDLER_FUNC(py_error_handler)
        asound = ctypes.cdll.LoadLibrary("libasound.so.2")
        asound.snd_lib_error_set_handler(_c_error_handler)
    except Exception:
        pass

    # Suppress warnings from third-party libraries (pydantic, litellm, etc.)
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    warnings.filterwarnings("ignore", category=UserWarning)
    warnings.filterwarnings("ignore", module=".*litellm.*")
    warnings.filterwarnings("ignore", module=".*pydantic.*")
    # Configure logging
    from src.core.paths import get_logs_dir
    log_dir = get_logs_dir(Path.cwd().resolve())
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_dir / f"{runtime}.log")],
        force=True,
    )

    sanitize_loggers()

def sanitize_loggers():
    """Strips stdout/stderr StreamHandlers from third-party loggers (LiteLLM, etc.)"""
    try:
        import litellm
        litellm.suppress_debug_info = True
    except ImportError:
        pass

    for name, logger_obj in logging.root.manager.loggerDict.items():
        if isinstance(logger_obj, logging.Logger):
            logger_obj.handlers = [
                h
                for h in logger_obj.handlers
                if getattr(h, "stream", None)
                not in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__)
            ]
            if "litellm" in name.lower():
                logger_obj.setLevel(logging.WARNING)
                logger_obj.propagate = False


def prewarm_markdown_highlighters() -> None:
    """Prewarms MarkdownIt and Pygments lexers to prevent first-turn streaming lag."""
    try:
        from markdown_it import MarkdownIt

        md = MarkdownIt("gfm-like")
        md.parse("```python\nprint('warmup')\n```")

        from pygments.lexers import get_lexer_by_name

        for lang in [
            "python",
            "bash",
            "json",
            "markdown",
            "text",
            "javascript",
            "typescript",
            "yaml",
            "html",
            "css",
        ]:
            try:
                get_lexer_by_name(lang)
            except Exception:
                pass
    except Exception as e:
        logging.getLogger("citrine.boot").debug("Failed to prewarm markdown: %s", e)
