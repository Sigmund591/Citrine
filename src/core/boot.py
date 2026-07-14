# Citrine v0.1.5
# src/core/boot.py
# Purpose: Initialize environmental settings, mute audio drivers, and sanitize loggers.

import ctypes
import os
import sys
import logging
import warnings
from pathlib import Path

_c_error_handler = None

def setup_environment():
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

    # Mute debugging output from LiteLLM by default
    try:
        import litellm
        litellm.suppress_debug_info = True
    except ImportError:
        pass

    # Configure logging
    log_dir = Path.cwd().resolve() / ".citrine" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_dir / "tui.log")],
        force=True,
    )

    sanitize_loggers()

def sanitize_loggers():
    """Strips stdout/stderr StreamHandlers from third-party loggers (LiteLLM, FastMCP, etc.)"""
    for name, l in logging.root.manager.loggerDict.items():
        if isinstance(l, logging.Logger):
            l.handlers = [
                h
                for h in l.handlers
                if getattr(h, "stream", None)
                not in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__)
            ]
            if "litellm" in name.lower():
                l.setLevel(logging.WARNING)
                l.propagate = False
