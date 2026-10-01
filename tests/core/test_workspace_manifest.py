# Citrine v0.5.0
# tests/core/test_workspace_manifest.py
# Purpose: Verify workspace_manifest.py loading, caching, tool policy, and
#          legacy skills.yaml fallback behavior.

from pathlib import Path

from src.core.workspace_manifest import (
    ToolPolicy,
    _parse_tool_policy,
    load,
)
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS


def _write_yaml(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


# ── Loading a valid workspace.yaml ────────────────────────────────────────

class TestLoadWorkspaceYaml:

    def test_loads_skills(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: code-intelligence
    description: "Code analysis"
    path: software-development/code-intelligence/SKILL.md
  - name: version-control
    description: "Git ops"
    path: software-development/version-control/SKILL.md
""")
        m = load(tmp_path)
        assert len(m.skills) == 2
        assert m.skills[0]["name"] == "code-intelligence"
        assert m.skills[1]["name"] == "version-control"

    def test_loads_mcp_servers(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
mcp:
  - name: filesystem
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
  - name: postgres
    command: npx
    args: ["-y", "@modelcontextprotocol/server-postgres", "postgresql://localhost/db"]
""")
        m = load(tmp_path)
        assert len(m.mcp_servers) == 2
        assert m.mcp_servers[0]["name"] == "filesystem"
        assert m.mcp_servers[1]["command"] == "npx"

    def test_loads_all_sections(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: test-skill
    description: "A test"
    path: test/SKILL.md
mcp:
  - name: test-mcp
    command: echo
    args: ["hello"]
tools:
  deny: [run_python_snippet]
""")
        m = load(tmp_path)
        assert len(m.skills) == 1
        assert len(m.mcp_servers) == 1
        assert m.tool_policy.mode == "deny"
        assert "run_python_snippet" in m.tool_policy.names


# ── Missing file → empty manifest ────────────────────────────────────────

class TestMissingFile:

    def test_no_files_returns_empty_manifest(self, tmp_path: Path):
        m = load(tmp_path)
        assert m.skills == []
        assert m.mcp_servers == []
        assert m.tool_policy.mode == "default"

    def test_empty_yaml_returns_empty_manifest(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", "")
        m = load(tmp_path)
        assert m.skills == []
        assert m.mcp_servers == []


# ── Skills-only (no mcp/tools) → defaults ────────────────────────────────

class TestSkillsOnly:

    def test_skills_only_keeps_default_policy(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: only-skill
    description: "Just one"
    path: test/SKILL.md
""")
        m = load(tmp_path)
        assert len(m.skills) == 1
        assert m.mcp_servers == []
        assert m.tool_policy.mode == "default"


# ── Tool policy: allow mode ───────────────────────────────────────────────

class TestToolPolicyAllow:

    def test_allow_sets_mode_and_names(self):
        policy = _parse_tool_policy({"allow": ["read_file", "web_search"]})
        assert policy.mode == "allow"
        assert policy.names == frozenset({"read_file", "web_search"})

    def test_allow_from_yaml(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
tools:
  allow: [read_file, web_search, final_answer]
""")
        m = load(tmp_path)
        assert m.tool_policy.mode == "allow"
        assert "read_file" in m.tool_policy.names


# ── Tool policy: deny mode ───────────────────────────────────────────────

class TestToolPolicyDeny:

    def test_deny_sets_mode_and_names(self):
        policy = _parse_tool_policy({"deny": ["run_bash_command"]})
        assert policy.mode == "deny"
        assert "run_bash_command" in policy.names

    def test_deny_from_yaml(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
tools:
  deny: [run_python_snippet, run_bash_command]
""")
        m = load(tmp_path)
        assert m.tool_policy.mode == "deny"
        assert m.tool_policy.names == frozenset({"run_python_snippet", "run_bash_command"})


# ── Tool policy: both allow+deny → error ─────────────────────────────────

class TestToolPolicyConflict:

    def test_both_allow_and_deny_falls_back_to_default(self):
        policy = _parse_tool_policy({
            "allow": ["read_file"],
            "deny": ["run_bash_command"],
        })
        assert policy.mode == "default"
        assert policy.names == frozenset()

    def test_both_from_yaml(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
tools:
  allow: [read_file]
  deny: [run_bash_command]
""")
        m = load(tmp_path)
        assert m.tool_policy.mode == "default"


# ── Legacy skills.yaml fallback ──────────────────────────────────────────

class TestLegacyFallback:

    def test_falls_back_to_skills_yaml(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "skills.yaml", """
skills:
  - name: legacy-skill
    description: "From old file"
    path: old/SKILL.md
""")
        m = load(tmp_path)
        assert len(m.skills) == 1
        assert m.skills[0]["name"] == "legacy-skill"
        # MCP and tool policy should be defaults
        assert m.mcp_servers == []
        assert m.tool_policy.mode == "default"

    def test_workspace_yaml_takes_priority_over_skills_yaml(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "skills.yaml", """
skills:
  - name: legacy-skill
    description: "Should be ignored"
    path: old/SKILL.md
""")
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: new-skill
    description: "From workspace.yaml"
    path: new/SKILL.md
""")
        m = load(tmp_path)
        assert len(m.skills) == 1
        assert m.skills[0]["name"] == "new-skill"


# ── Direct Loading ─────────────────────────────────────────────────────────

class TestDirectLoading:

    def test_same_path_returns_consistent_data(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: cached
    description: "test"
    path: test/SKILL.md
""")
        m1 = load(tmp_path)
        m2 = load(tmp_path)
        assert m1 == m2

    def test_reloading_reflects_disk_changes(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: first
    description: "test"
    path: test/SKILL.md
""")
        m1 = load(tmp_path)
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills:
  - name: second
    description: "test"
    path: test/SKILL.md
""")
        m2 = load(tmp_path)
        assert m2.skills[0]["name"] == "second"
        assert m1 != m2


# ── Malformed input ──────────────────────────────────────────────────────

class TestMalformedInput:

    def test_invalid_yaml_returns_empty(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", "{{invalid yaml")
        m = load(tmp_path)
        assert m.skills == []

    def test_skills_not_a_list_returns_empty(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
skills: "not a list"
""")
        m = load(tmp_path)
        assert m.skills == []

    def test_mcp_not_a_list_returns_empty(self, tmp_path: Path):
        _write_yaml(tmp_path / ".citrine" / "workspace.yaml", """
mcp: "not a list"
""")
        m = load(tmp_path)
        assert m.mcp_servers == []

    def test_tools_allow_not_a_list_returns_default(self):
        policy = _parse_tool_policy({"allow": "not_a_list"})
        assert policy.mode == "default"

    def test_tools_deny_not_a_list_returns_default(self):
        policy = _parse_tool_policy({"deny": "not_a_list"})
        assert policy.mode == "default"


# ── ToolRegistry integration ────────────────────────────────────────────

class TestToolRegistryIntegration:
    """Verify that ToolRegistry.apply_tool_policy correctly narrows the set."""

    def test_deny_removes_from_defaults(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy(mode="deny", names=frozenset({"run_python_snippet"}))
        reg.apply_tool_policy(policy)
        assert "run_python_snippet" not in reg.unlocked_tools
        assert "final_answer" in reg.unlocked_tools  # safety invariant

    def test_allow_replaces_defaults(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy(mode="allow", names=frozenset({"read_file", "web_search"}))
        reg.apply_tool_policy(policy)
        assert reg.unlocked_tools == {"read_file", "web_search", "final_answer"}

    def test_allow_always_includes_final_answer(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy(mode="allow", names=frozenset({"read_file"}))
        reg.apply_tool_policy(policy)
        assert "final_answer" in reg.unlocked_tools

    def test_deny_cannot_remove_final_answer(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy(mode="deny", names=frozenset({"final_answer"}))
        reg.apply_tool_policy(policy)
        assert "final_answer" in reg.unlocked_tools

    def test_clear_discovered_tools_uses_policy_base(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy(mode="deny", names=frozenset({"grep"}))
        reg.apply_tool_policy(policy)

        # Simulate skill unlock expanding the set
        reg.unlock_tool("special_tool")
        assert "special_tool" in reg.unlocked_tools

        # Reset should go back to policy-adjusted base, not raw defaults
        reg.clear_discovered_tools()
        assert "special_tool" not in reg.unlocked_tools
        assert "grep" not in reg.unlocked_tools
        assert "final_answer" in reg.unlocked_tools

    def test_default_policy_preserves_all_defaults(self):
        from src.tools.tool_executor import ToolRegistry
        reg = ToolRegistry()
        policy = ToolPolicy()  # mode="default"
        reg.apply_tool_policy(policy)
        assert reg.unlocked_tools == set(DEFAULT_UNLOCKED_TOOLS)


class TestResolveSkillFile:

    def test_resolve_skill_file_dict_and_str(self, tmp_path: Path):
        from src.core.workspace_manifest import resolve_skill_file

        workspace_root = tmp_path / "workspace"
        install_dir = tmp_path / "install"
        workspace_root.mkdir()
        install_dir.mkdir()

        # 1. Empty or missing path returns None
        assert resolve_skill_file({}, workspace_root, install_dir) is None
        assert resolve_skill_file("", workspace_root, install_dir) is None
        assert resolve_skill_file({"path": ""}, workspace_root, install_dir) is None

        # 2. Workspace .citrine/skills/path takes precedence
        skill_in_citrine = workspace_root / ".citrine" / "skills" / "custom" / "SKILL.md"
        skill_in_citrine.parent.mkdir(parents=True)
        skill_in_citrine.write_text("custom skill", encoding="utf-8")

        res = resolve_skill_file({"path": "custom/SKILL.md"}, workspace_root, install_dir)
        assert res == skill_in_citrine.resolve()

        # String parameter also works
        res_str = resolve_skill_file("custom/SKILL.md", workspace_root, install_dir)
        assert res_str == skill_in_citrine.resolve()

        # 3. Fallback to install_dir/skills/path
        skill_in_install = install_dir / "skills" / "builtin" / "SKILL.md"
        skill_in_install.parent.mkdir(parents=True)
        skill_in_install.write_text("builtin skill", encoding="utf-8")

        res_install = resolve_skill_file("builtin/SKILL.md", workspace_root, install_dir)
        assert res_install == skill_in_install.resolve()

        # 4. Absolute path
        abs_file = tmp_path / "standalone_SKILL.md"
        abs_file.write_text("standalone", encoding="utf-8")
        assert resolve_skill_file(str(abs_file), workspace_root, install_dir) == abs_file

