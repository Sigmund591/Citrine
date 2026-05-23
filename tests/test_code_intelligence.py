# Citrine v0.0.6
# tests/test_code_intelligence.py
# Version: 1
# Purpose: Verifies ASTManager project outline, function/class reference lookup,
#          and single-file outline generation against synthetic Python source files.

import pytest
from pathlib import Path
from src.tools.code_intelligence import ASTManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def workspace(tmp_path):
    """Populate a minimal Python project for AST tests."""
    src = tmp_path / "src"
    src.mkdir()

    (src / "models.py").write_text(
        """\
class Animal:
    \"\"\"Base animal class.\"\"\"
    def speak(self):
        pass

class Dog(Animal):
    def speak(self):
        return "woof"

def create_animal(name):
    return Animal()
""",
        encoding="utf-8",
    )

    (src / "utils.py").write_text(
        """\
def helper(x, y):
    \"\"\"A helper function.\"\"\"
    return x + y

def call_helper():
    return helper(1, 2)
""",
        encoding="utf-8",
    )

    (src / "broken.py").write_text(
        "def oops(\n    # syntax error\n",
        encoding="utf-8",
    )

    return ASTManager(tmp_path)


# ---------------------------------------------------------------------------
# get_project_outline
# ---------------------------------------------------------------------------

def test_get_project_outline_lists_files(workspace):
    result = workspace.get_project_outline()
    assert "models.py" in result or "src" in result


def test_get_project_outline_lists_classes(workspace):
    result = workspace.get_project_outline()
    assert "Animal" in result
    assert "Dog" in result


def test_get_project_outline_lists_functions(workspace):
    result = workspace.get_project_outline()
    assert "helper" in result
    assert "create_animal" in result


def test_get_project_outline_returns_string(workspace):
    assert isinstance(workspace.get_project_outline(), str)


def test_get_project_outline_skips_broken_file_gracefully(workspace):
    result = workspace.get_project_outline()
    # broken.py has a SyntaxError — must not crash, result still has the other files
    assert "Animal" in result


# ---------------------------------------------------------------------------
# find_function_references
# ---------------------------------------------------------------------------

def test_find_function_references_finds_definition(workspace):
    result = workspace.find_function_references("helper")
    assert "[DEF]" in result
    assert "helper" in result


def test_find_function_references_finds_call_site(workspace):
    result = workspace.find_function_references("helper")
    assert "[CALL]" in result


def test_find_function_references_not_found(workspace):
    result = workspace.find_function_references("nonexistent_function_xyz")
    assert "No references found" in result


def test_find_function_references_method_call(workspace):
    result = workspace.find_function_references("speak")
    # speak is defined in both Animal and Dog — both should appear
    assert "speak" in result


# ---------------------------------------------------------------------------
# find_class_references
# ---------------------------------------------------------------------------

def test_find_class_references_finds_definition(workspace):
    result = workspace.find_class_references("Animal")
    assert "[DEF]" in result


def test_find_class_references_finds_inheritance(workspace):
    result = workspace.find_class_references("Animal")
    assert "[INHERIT]" in result


def test_find_class_references_finds_instantiation(workspace):
    result = workspace.find_class_references("Animal")
    assert "[INSTANTIATE]" in result


def test_find_class_references_not_found(workspace):
    result = workspace.find_class_references("NoSuchClass99")
    assert "No references found" in result


# ---------------------------------------------------------------------------
# get_file_outline
# ---------------------------------------------------------------------------

def test_get_file_outline_returns_class_info(workspace):
    result = workspace.get_file_outline("src/models.py")
    assert "Animal" in result
    assert "Dog" in result


def test_get_file_outline_returns_function_info(workspace):
    result = workspace.get_file_outline("src/utils.py")
    assert "helper" in result


def test_get_file_outline_missing_file_returns_error(workspace):
    result = workspace.get_file_outline("src/does_not_exist.py")
    assert "Error" in result or "not found" in result


def test_get_file_outline_syntax_error_returns_error_string(workspace):
    result = workspace.get_file_outline("src/broken.py")
    assert "Syntax Error" in result or "Error" in result


def test_get_file_outline_returns_line_numbers(workspace):
    result = workspace.get_file_outline("src/models.py")
    assert "Line" in result


def test_get_file_outline_lists_imports(workspace, tmp_path):
    (tmp_path / "src" / "importer.py").write_text(
        "import os\nfrom pathlib import Path\n", encoding="utf-8"
    )
    result = workspace.get_file_outline("src/importer.py")
    assert "IMPORTS" in result


if __name__ == "__main__":
    pytest.main(["-v", __file__])
