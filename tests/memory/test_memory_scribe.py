# Citrine
# tests/memory/test_memory_scribe.py
# Purpose: Unit tests for MemoryScribe and clear_scratchpad, focusing on OKF frontmatter parsing,
#          MEMORY.md index generation, OKF conformance validation, and scratchpad scrubbing.

from pathlib import Path

import pytest

from src.memory import clear_scratchpad as clear_scratchpad_reexported
from src.memory.memory_scribe import MemoryScribe, clear_scratchpad


def test_parse_frontmatter_valid():
    content = """---
type: Metric
title: Customer Lifetime Value
description: 90-day LTV metric calculated from completed orders.
tags: [finance, growth]
resource: https://internal.acme/metrics/ltv
status: stable
---

# Definition
LTV represents cumulative net revenue.
"""
    meta, body = MemoryScribe.parse_frontmatter(content)
    assert meta["type"] == "Metric"
    assert meta["title"] == "Customer Lifetime Value"
    assert meta["description"] == "90-day LTV metric calculated from completed orders."
    assert meta["tags"] == ["finance", "growth"]
    assert meta["status"] == "stable"
    assert "LTV represents cumulative net revenue." in body


def test_parse_frontmatter_legacy_markdown():
    content = """# System Architecture Notes

This document describes the architectural layout of the agent.
"""
    meta, body = MemoryScribe.parse_frontmatter(content)
    assert meta == {}
    assert body == content


def test_parse_frontmatter_malformed_yaml():
    content = """---
type: [unclosed list
---

# Heading
Some content
"""
    meta, body = MemoryScribe.parse_frontmatter(content)
    # Malformed YAML should safely fallback without raising
    assert meta == {}
    assert body == content


def test_parse_frontmatter_incomplete_separator():
    content = """---
type: Playbook
title: Missing closing fence
"""
    meta, body = MemoryScribe.parse_frontmatter(content)
    assert meta == {}
    assert body == content


def test_rebuild_memory_index_mixed_content(tmp_path: Path):
    domain_dir = tmp_path / "domain"
    domain_dir.mkdir(parents=True)

    # 1. OKF file with frontmatter
    okf_file = domain_dir / "sales_pipeline.md"
    okf_file.write_text(
        """---
type: Dataset
title: Sales Pipeline
description: Core sales dataset containing transactions.
tags: [sales, bq]
---
# Schema
Details here.
""",
        encoding="utf-8",
    )

    # 2. Legacy markdown file without frontmatter
    legacy_file = domain_dir / "legacy_notes.md"
    legacy_file.write_text(
        """# General Architecture

Contains general developer guidelines.
""",
        encoding="utf-8",
    )

    MemoryScribe.rebuild_memory_index(tmp_path, ["domain"])

    index_file = tmp_path / "MEMORY.md"
    assert index_file.exists()
    content = index_file.read_text(encoding="utf-8")

    # Verify OKF entry
    assert "- **`.citrine/memory/domain/sales_pipeline.md`** `[Dataset]` — Sales Pipeline" in content
    assert "_Core sales dataset containing transactions._" in content
    assert "`tags: [sales, bq]`" in content

    # Verify legacy entry fallback
    assert "- **`.citrine/memory/domain/legacy_notes.md`** — General Architecture" in content
    assert "_Contains general developer guidelines._" in content


def test_validate_okf_conformance(tmp_path: Path):
    domain_dir = tmp_path / "domain"
    tools_dir = tmp_path / "tools"
    domain_dir.mkdir(parents=True)
    tools_dir.mkdir(parents=True)

    # Conformant
    (domain_dir / "valid_concept.md").write_text(
        """---
type: Table
title: Valid Concept
---
# Content
""",
        encoding="utf-8",
    )

    # Non-conformant (no frontmatter)
    (domain_dir / "legacy.md").write_text(
        """# Legacy
Content
""",
        encoding="utf-8",
    )

    # Non-conformant (frontmatter missing 'type')
    (tools_dir / "missing_type.md").write_text(
        """---
title: Missing Type
---
# Content
""",
        encoding="utf-8",
    )

    # Reserved file (should be skipped by validator)
    (domain_dir / "index.md").write_text("# Index\n", encoding="utf-8")

    report = MemoryScribe.validate_okf_conformance(tmp_path, ["domain", "tools"])

    assert report["total_files"] == 3
    assert len(report["conformant"]) == 1
    assert "domain/valid_concept.md" in report["conformant"]
    assert len(report["non_conformant"]) == 2
    assert "domain/legacy.md" in report["non_conformant"]
    assert "tools/missing_type.md" in report["non_conformant"]
    assert abs(report["conformance_rate"] - (1 / 3)) < 1e-6


def test_rebuild_index_instance_method(tmp_path: Path):
    scribe = MemoryScribe(tmp_path, "test_session")
    domain_dir = tmp_path / ".citrine" / "memory" / "domain"
    domain_dir.mkdir(parents=True, exist_ok=True)

    (domain_dir / "new_guide.md").write_text(
        "---\ntype: Guide\ntitle: New Guide\ndescription: Live test guide.\n---\n# Guide\n",
        encoding="utf-8",
    )

    scribe.rebuild_index()
    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    content = memory_md.read_text(encoding="utf-8")
    assert "new_guide.md" in content
    assert "New Guide" in content


@pytest.mark.asyncio
async def test_archive_if_large_saves_and_truncates(tmp_path: Path):
    """Outputs exceeding max_chars must be saved to tool_results/ and truncated."""
    scribe = MemoryScribe(tmp_path, "session_archive_test")
    turn_dir = scribe.create_turn_context("turn_001")
    artifacts_dir = turn_dir / "Artifacts"

    huge_payload = "A" * 15000
    res = await scribe.archive_if_large(
        tool_name="run_bash_command",
        result=huge_payload,
        output_folder=str(artifacts_dir),
        max_chars=1000,
    )

    # 1. Check returned content has system notice and truncation
    assert "<system_notice>OUTPUT TOO LARGE:" in res
    assert len(res) < len(huge_payload)

    # 2. Check full file was written to sibling tool_results/
    tool_results_dir = turn_dir / "tool_results"
    saved_files = list(tool_results_dir.glob("tool_out_run_bash_command_*.txt"))
    assert len(saved_files) == 1
    assert saved_files[0].read_text(encoding="utf-8") == huge_payload


@pytest.mark.asyncio
async def test_archive_if_large_below_threshold_untouched(tmp_path: Path):
    """Outputs at or below max_chars must not write files or truncate."""
    scribe = MemoryScribe(tmp_path, "session_archive_test")
    turn_dir = scribe.create_turn_context("turn_002")
    artifacts_dir = turn_dir / "Artifacts"

    small_payload = "Normal tool output"
    res = await scribe.archive_if_large(
        tool_name="read_file",
        result=small_payload,
        output_folder=str(artifacts_dir),
        max_chars=1000,
    )
    assert res == small_payload
    tool_results_dir = turn_dir / "tool_results"
    assert len(list(tool_results_dir.glob("*"))) == 0


@pytest.mark.asyncio
async def test_write_turn_persists_files_and_fts(tmp_path: Path):
    """write_turn must write turn.md, chat_history.json, and insert into turns_fts."""
    from src.agents.session_log import SessionLog

    scribe = MemoryScribe(tmp_path, "session_write_test")
    turn_dir = scribe.create_turn_context("turn_001")

    session_log = SessionLog()
    session_log.append(kind="user", content="Build a parser", timestamp="2026-09-24 10:00:00", turn=1)
    session_log.append(kind="assistant", content="Parser created", timestamp="2026-09-24 10:01:00", turn=1)

    await scribe.write_turn(
        turn_dir=turn_dir,
        turn_id="turn_001",
        user_goal="Build a parser",
        session_log=session_log,
    )

    # 1. Verify turn.md
    turn_md = turn_dir / "turn.md"
    assert turn_md.exists()
    turn_text = turn_md.read_text(encoding="utf-8")
    assert "**User Goal:** Build a parser" in turn_text
    assert "Parser created" in turn_text

    # 2. Verify chat_history.json
    chat_json = turn_dir / "chat_history.json"
    assert chat_json.exists()

    # 3. Verify SQLite FTS insertion
    async with scribe.db.session() as conn:
        cursor = await conn.execute(
            "SELECT turn_id, user_goal FROM turns_fts WHERE turns_fts MATCH 'parser'"
        )
        row = await cursor.fetchone()
        assert row is not None
        assert row["turn_id"] == "turn_001"


def test_clear_scratchpad_with_scribe_instance(tmp_path: Path):
    """clear_scratchpad(scribe) must truncate an existing scratchpad file."""
    scribe = MemoryScribe(tmp_path, "session_sp_scribe")
    scribe.session_dir.mkdir(parents=True, exist_ok=True)
    sp_path = scribe.scratchpad_path
    sp_path.write_text("# Hypotheses\nSome intermediate notes.", encoding="utf-8")
    assert sp_path.read_text(encoding="utf-8") != ""

    clear_scratchpad(scribe)
    assert sp_path.read_text(encoding="utf-8") == ""


def test_clear_scratchpad_with_session_dir_path(tmp_path: Path):
    """clear_scratchpad(session_dir=...) must truncate scratchpad when scribe is None."""
    session_dir = tmp_path / "sessions" / "session_sp_dir"
    session_dir.mkdir(parents=True, exist_ok=True)
    sp_path = session_dir / "scratchpad.md"
    sp_path.write_text("# Hypotheses via explicit session_dir.", encoding="utf-8")
    assert sp_path.read_text(encoding="utf-8") != ""

    clear_scratchpad(session_dir=session_dir)
    assert sp_path.read_text(encoding="utf-8") == ""


def test_clear_scratchpad_none_safe():
    """clear_scratchpad with no scribe and no session_dir must safely no-op without raising."""
    clear_scratchpad()
    clear_scratchpad(scribe=None, session_dir=None)


def test_clear_scratchpad_nonexistent_dir(tmp_path: Path):
    """clear_scratchpad with a nonexistent session directory must safely no-op."""
    nonexistent = tmp_path / "nonexistent_session"
    clear_scratchpad(session_dir=nonexistent)
    assert not (nonexistent / "scratchpad.md").exists()


def test_clear_scratchpad_duck_typed_callable():
    """clear_scratchpad must invoke clear_scratchpad on any object providing that method."""
    class MockScribe:
        def __init__(self):
            self.calls = 0

        def clear_scratchpad(self):
            self.calls += 1

    mock = MockScribe()
    clear_scratchpad(mock)
    assert mock.calls == 1


def test_clear_scratchpad_reexport_contract():
    """src.memory must re-export clear_scratchpad matching the canonical definition."""
    assert clear_scratchpad_reexported is clear_scratchpad


