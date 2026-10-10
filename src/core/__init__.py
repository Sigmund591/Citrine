# Citrine
# src/core/__init__.py
# Purpose: Core engine package facade — paths, config, schemas, probes, commands, and version.

from src.core import config
from src.core.checkpoint import WorkspaceCheckpointManager, checkpoint_mgr
from src.core.commands import (
    COMMAND_REGISTRY,
    SUPPORTED_MODES,
    CommandScope,
    resolve_command,
)
from src.core.config import (
    DEFAULT_BACKEND,
    DEFAULT_CONTEXT_WINDOW,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    get_active_backend,
    get_active_context_window,
    get_active_max_output_tokens,
    get_active_model,
    resolve_backend_for_model,
)
from src.core.paths import (
    CITRINE_SUBDIR,
    IGNORED_PARTS,
    INSTALL_DIR,
    WORKSPACE_ROOT,
    get_citrine_dir,
    get_db_path,
    get_logs_dir,
    get_memory_dir,
    get_murmurs_path,
    get_prompts_dir,
    get_pronunciations_path,
    get_session_dir,
    get_sessions_dir,
    get_turns_dir,
    get_workspace_manifest_path,
    get_workspace_root,
)
from src.core.probes import (
    get_memory_metrics,
    get_pulled_models,
    get_system_info,
    is_ast_available,
    is_tui_available,
    is_web_available,
    load_murmurs,
)
from src.core.schemas import LLMRequest, LLMResponse, TurnEvent
from src.core.version import VERSION, __version__

__all__ = [
    "CITRINE_SUBDIR",
    "COMMAND_REGISTRY",
    "DEFAULT_BACKEND",
    "DEFAULT_CONTEXT_WINDOW",
    "DEFAULT_MAX_OUTPUT_TOKENS",
    "DEFAULT_MODEL",
    "IGNORED_PARTS",
    "INSTALL_DIR",
    "SUPPORTED_MODES",
    "VERSION",
    "WORKSPACE_ROOT",
    "CommandScope",
    "LLMRequest",
    "LLMResponse",
    "TurnEvent",
    "WorkspaceCheckpointManager",
    "__version__",
    "checkpoint_mgr",
    "config",
    "get_active_backend",
    "get_active_context_window",
    "get_active_max_output_tokens",
    "get_active_model",
    "get_citrine_dir",
    "get_db_path",
    "get_logs_dir",
    "get_memory_dir",
    "get_memory_metrics",
    "get_murmurs_path",
    "get_prompts_dir",
    "get_pronunciations_path",
    "get_pulled_models",
    "get_session_dir",
    "get_sessions_dir",
    "get_system_info",
    "get_turns_dir",
    "get_workspace_manifest_path",
    "get_workspace_root",
    "is_ast_available",
    "is_tui_available",
    "is_web_available",
    "load_murmurs",
    "resolve_backend_for_model",
    "resolve_command",
]
