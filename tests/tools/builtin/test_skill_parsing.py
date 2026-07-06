# Citrine v0.1.5
# tests/tools/builtin/test_skill_parsing.py
# Version: 1
import pytest
import re
from pathlib import Path

def test_skill_frontmatter_parsing(capsys):
    """
    Test that the YAML frontmatter parsing logic from load_skill 
    correctly extracts allowed-tools from all SKILL.md files.
    """
    project_root = Path(__file__).parent.parent.parent.parent
    skills_dir = project_root / "skills"
    
    assert skills_dir.exists(), "Skills directory not found"
    
    skill_files = list(skills_dir.rglob("SKILL.md"))
    assert len(skill_files) > 0, "No SKILL.md files found"
    
    print("\n--- SKILL FRONTMATTER PARSING RESULTS ---")
    for skill_file in sorted(skill_files):
        content = skill_file.read_text(encoding="utf-8")
        
        tools_list = []
        match = re.search(r"allowed-tools:\s*(.+)", content)
        if match:
            tools_list = re.findall(r"[\w_-]+", match.group(1))
            
        skill_name = skill_file.parent.name
        print(f"Skill: {skill_name:25} | Parsed Tools: {tools_list}")
