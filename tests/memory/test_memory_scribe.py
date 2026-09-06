# Citrine v0.3.0
# tests/memory/test_memory_scribe.py
# Purpose: Unit tests for MemoryScribe, focusing on OKF frontmatter parsing,
#          MEMORY.md index generation, and OKF conformance validation.

import pytest
from pathlib import Path
from src.memory.memory_scribe import MemoryScribe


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

