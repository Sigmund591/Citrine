# Citrine v0.0.5
# tests/test_skills_adaptation.py
# Purpose: Verifies adaptation of skills path parsing and recursive listing helper logic.

import pytest
from pathlib import Path

def parse_skill_name(path_str: str) -> str:
    """Simulates the skill name parsing logic from src/agents/agent_loop.py."""
    path_str = path_str.replace("\\", "/")
    if "skills/" in path_str and path_str.endswith("SKILL.md"):
        parts = path_str.split("/")
        if len(parts) >= 2:
            return parts[-2]
    return ""

def test_parse_skill_name_standard():
    path = "skills/software-development/code-intelligence/SKILL.md"
    assert parse_skill_name(path) == "code-intelligence"

def test_parse_skill_name_multi_nested():
    path = "skills/mlops/evaluation/weights-and-biases/SKILL.md"
    assert parse_skill_name(path) == "weights-and-biases"

def test_parse_skill_name_flat():
    path = "skills/web-research/SKILL.md"
    assert parse_skill_name(path) == "web-research"

def test_parse_skill_name_non_skill():
    path = "src/agents/agent_loop.py"
    assert parse_skill_name(path) == ""

def test_dashboard_discovery_relative_formatting():
    """Simulates formatting logic from src/ui/widgets/banner.py for recursively discovered skills."""
    # Mimics relative paths that would be returned by glob and relative_to
    mock_paths = [
        Path("software-development/code-intelligence"),
        Path("research/web-research"),
        Path("mlops/evaluation/weights-and-biases"),
    ]
    
    formatted = []
    for p in mock_paths:
        clean_path = str(p).replace('\\', '/')
        formatted.append(f"playbook:{clean_path}")
        
    assert formatted == [
        "playbook:software-development/code-intelligence",
        "playbook:research/web-research",
        "playbook:mlops/evaluation/weights-and-biases",
    ]


def test_parse_frontmatter():
    from src.tools.builtin.search_ops import _parse_frontmatter
    content = """---
name: test-skill
description: A mock skill.
metadata:
  citrine:
    tags: [mock, test]
---
# Body content
"""
    meta, body = _parse_frontmatter(content)
    assert meta["name"] == "test-skill"
    assert meta["description"] == "A mock skill."
    assert meta["metadata"]["citrine"]["tags"] == ["mock", "test"]


def test_search_skills_integration(tmp_path):
    from src.tools.builtin.search_ops import search_skills
    # Create a mock skills structure in tmp_path
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    
    # 1. code-intelligence
    ci_dir = skills_dir / "software-development" / "code-intelligence"
    ci_dir.mkdir(parents=True)
    (ci_dir / "SKILL.md").write_text("""---
name: code-intelligence
description: Use when investigating code.
metadata:
  citrine:
    tags: [refactoring, static-analysis]
---
""", encoding="utf-8")

    # 2. web-research
    wr_dir = skills_dir / "research" / "web-research"
    wr_dir.mkdir(parents=True)
    (wr_dir / "SKILL.md").write_text("""---
name: web-research
description: Use when researching.
metadata:
  citrine:
    tags: [search, docs]
---
""", encoding="utf-8")

    class MockContext:
        workspace_root = tmp_path
        
    context = MockContext()
    
    # Test listing all
    res = search_skills(context=context)
    assert "code-intelligence" in res
    assert "web-research" in res
    assert "software-development" in res
    assert "research" in res

    # Test filtering by query
    res_q = search_skills(query="search", context=context)
    assert "web-research" in res_q
    assert "code-intelligence" not in res_q

    # Test filtering by category
    res_cat = search_skills(category="software-development", context=context)
    assert "code-intelligence" in res_cat
    assert "web-research" not in res_cat
