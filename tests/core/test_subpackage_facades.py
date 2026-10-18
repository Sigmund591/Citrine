# Citrine
# tests/core/test_subpackage_facades.py
# Purpose: Regression tests ensuring all Citrine sub-packages export standardized public facades via __all__.

import importlib


def test_intelligence_facade():
    """src.intelligence must export ASTManager, Symbol, and AST_DISABLED_NOTICE."""
    mod = importlib.import_module("src.intelligence")
    assert hasattr(mod, "__all__")
    assert "ASTManager" in mod.__all__
    assert "Symbol" in mod.__all__
    assert "AST_DISABLED_NOTICE" in mod.__all__


def test_tools_facade():
    """src.tools must export canonical registry and workspace context APIs."""
    mod = importlib.import_module("src.tools")
    assert hasattr(mod, "__all__")
    expected = [
        "ToolRegistry",
        "WorkspaceContext",
        "discover_builtin_tools",
        "default_registry",
        "toolbox",
        "get_executor",
        "session_scope",
    ]
    for symbol in expected:
        assert symbol in mod.__all__
        assert hasattr(mod, symbol)


def test_memory_facade():
    """src.memory must export MemoryScribe, DatabaseManager, and rollback/session APIs."""
    mod = importlib.import_module("src.memory")
    assert hasattr(mod, "__all__")
    expected = [
        "MemoryScribe",
        "DatabaseManager",
        "rollback_turn_state",
        "resolve_undo_target",
        "list_disk_sessions",
        "load_session_log",
        "save_presentation_snapshot",
        "load_presentation_snapshot",
    ]
    for symbol in expected:
        assert symbol in mod.__all__
        assert hasattr(mod, symbol)


def test_core_facade():
    """src.core must export configuration, paths, schemas, and availability probes."""
    mod = importlib.import_module("src.core")
    assert hasattr(mod, "__all__")
    expected = [
        "INSTALL_DIR",
        "WORKSPACE_ROOT",
        "config",
        "DEFAULT_MODEL",
        "get_active_model",
        "get_active_backend",
        "get_active_context_window",
        "get_active_max_output_tokens",
        "get_model_limits",
        "is_ast_available",
        "is_web_available",
        "is_tui_available",
        "TurnEvent",
        "LLMRequest",
        "LLMResponse",
    ]
    for symbol in expected:
        assert symbol in mod.__all__
        assert hasattr(mod, symbol)


def test_agents_facade():
    """src.agents must export ReActAgent, SessionLog, TurnBudget, and LLMAdapter."""
    mod = importlib.import_module("src.agents")
    assert hasattr(mod, "__all__")
    expected = [
        "ReActAgent",
        "SessionLog",
        "TurnBudget",
        "LLMAdapter",
        "ToolApprovalGate",
        "AgentUIBridge",
    ]
    for symbol in expected:
        assert symbol in mod.__all__
        assert hasattr(mod, symbol)
