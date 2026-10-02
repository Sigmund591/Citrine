# Citrine v0.6.0
# tests/core/test_packaging.py
# Purpose: Regression tests for v0.6.0 pyproject.toml packaging and optional dependency boundaries.

import tomllib

from src.core.paths import INSTALL_DIR


def test_pyproject_dependencies_decoupling():
    """Verify that heavy subsystem wheels are decoupled from minimal core dependencies."""
    pyproject_path = INSTALL_DIR / "pyproject.toml"
    assert pyproject_path.exists(), f"pyproject.toml not found at {pyproject_path}"

    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    project = data.get("project", {})
    base_deps = [dep.split(">=")[0].split("<")[0].strip() for dep in project.get("dependencies", [])]
    opt_deps = project.get("optional-dependencies", {})

    # Invariant: Heavy wheels must NEVER be in base dependencies
    forbidden_in_base = [
        "tree-sitter",
        "tree-sitter-javascript",
        "tree-sitter-typescript",
        "tree-sitter-rust",
        "tree-sitter-go",
        "tree-sitter-c",
        "tree-sitter-cpp",
        "fastapi",
        "uvicorn",
        "websockets",
        "textual",
        "torch",
        "kokoro",
        "RealtimeSTT",
    ]
    for forbidden in forbidden_in_base:
        assert forbidden not in base_deps, (
            f"'{forbidden}' must not be in core project.dependencies; "
            f"it must belong to project.optional-dependencies."
        )

    # Invariant: Optional extras must be properly defined
    expected_extras = ["intelligence", "web", "tui", "voice", "all", "dev"]
    for extra in expected_extras:
        assert extra in opt_deps, f"Missing expected optional extra '{extra}'"

    # Invariant: Intelligence extra must contain tree-sitter, ruff, and mypy packages
    intel_deps = [d.split(">=")[0].strip() for d in opt_deps["intelligence"]]
    assert "tree-sitter" in intel_deps
    assert "tree-sitter-javascript" in intel_deps
    assert "tree-sitter-rust" in intel_deps
    assert "ruff" in intel_deps
    assert "mypy" in intel_deps

    # Invariant: Web extra must contain ASGI/WebSocket packages
    web_deps = [d.split(">=")[0].strip() for d in opt_deps["web"]]
    assert "fastapi" in web_deps
    assert "uvicorn" in web_deps
    assert "websockets" in web_deps

    # Invariant: TUI extra must contain Textual
    tui_deps = [d.split(">=")[0].strip() for d in opt_deps["tui"]]
    assert "textual" in tui_deps

    # Invariant: Meta-extra 'all' must cover optional capabilities
    all_deps = opt_deps["all"]
    assert any("intelligence" in d and "web" in d and "tui" in d for d in all_deps)
