# Citrine v0.2.0
# tests/test_daemon_logic.py
# Version: 2
import os
from pathlib import Path

from src.daemon import IdleDaemon


def _make_session(root: Path, name: str, dreamed: bool = False) -> Path:
    session = root / ".citrine" / "sessions" / name
    (session / "turns").mkdir(parents=True)
    if dreamed:
        (session / ".dreamed").touch()
    return session


def _make_file_tree(root: Path) -> Path:
    citrine_dir = root / ".citrine"
    citrine_dir.mkdir(parents=True, exist_ok=True)
    ft = citrine_dir / "FILE_TREE.md"
    ft.write_text("# tree", encoding="utf-8")
    return ft


def _make_wiki(root: Path) -> Path:
    wiki = root / ".citrine" / "memory" / "domain" / "workspace_overview.md"
    wiki.parent.mkdir(parents=True, exist_ok=True)
    wiki.write_text("# overview", encoding="utf-8")
    return wiki


def _bump_mtime(path: Path, seconds: float = 10.0) -> None:
    stat = path.stat()
    os.utime(path, (stat.st_atime + seconds, stat.st_mtime + seconds))


def test_empty_workspace_has_no_candidates(tmp_path):
    daemon = IdleDaemon(tmp_path)
    assert daemon.get_unconsolidated_sessions() == []


def test_active_session_excluded_from_candidates(tmp_path):
    _make_session(tmp_path, "20260722_100000")
    _make_session(tmp_path, "20260722_110000")
    daemon = IdleDaemon(
        tmp_path, get_active_session_id=lambda: "20260722_110000"
    )
    names = [p.name for p in daemon.get_unconsolidated_sessions()]
    assert names == ["20260722_100000"]


def test_all_sessions_candidates_without_active_callback(tmp_path):
    _make_session(tmp_path, "20260722_100000")
    _make_session(tmp_path, "20260722_110000")
    _make_session(tmp_path, "20260722_120000", dreamed=True)
    daemon = IdleDaemon(tmp_path)
    names = sorted(p.name for p in daemon.get_unconsolidated_sessions())
    assert names == ["20260722_100000", "20260722_110000"]


def test_push_status_suppressed_while_agent_busy(tmp_path):
    statuses = []
    busy = {"flag": True}
    daemon = IdleDaemon(
        tmp_path,
        status_callback=statuses.append,
        is_agent_busy=lambda: busy["flag"],
    )
    daemon._push_status("Dreaming")
    assert statuses == []
    busy["flag"] = False
    daemon._push_status("Idle")
    assert statuses == ["Idle"]


def test_wiki_missing_retry_cap_and_reset(tmp_path):
    ft = _make_file_tree(tmp_path)
    daemon = IdleDaemon(tmp_path)

    # Missing wiki is due until the failure cap is reached.
    assert daemon._wiki_state() == (True, False)

    mtime = daemon._file_tree_mtime()
    daemon._wiki_retry_count = 3
    daemon._wiki_attempt_mtime = mtime
    assert daemon._wiki_state() == (False, False)

    # Re-indexing the workspace (FILE_TREE.md mtime change) resets the cap.
    _bump_mtime(ft)
    assert daemon._wiki_state() == (True, False)
    assert daemon._wiki_retry_count == 0


def test_wiki_staleness_tracks_file_tree_mtime(tmp_path):
    ft = _make_file_tree(tmp_path)
    _make_wiki(tmp_path)
    daemon = IdleDaemon(tmp_path)

    # Baseline captured at construction: nothing due, nothing stale.
    assert daemon._wiki_state() == (False, False)

    _bump_mtime(ft)
    assert daemon._wiki_state() == (False, True)

    # A successful wiki pass re-baselines and clears staleness.
    daemon._wiki_synced_mtime = daemon._file_tree_mtime()
    assert daemon._wiki_state() == (False, False)


def test_wiki_baseline_adopted_when_missing_at_startup(tmp_path):
    # Wiki exists but FILE_TREE.md appears only after the daemon started:
    # the first observation becomes the baseline instead of flagging stale.
    _make_wiki(tmp_path)
    daemon = IdleDaemon(tmp_path)
    assert daemon._wiki_synced_mtime is None

    _make_file_tree(tmp_path)
    assert daemon._wiki_state() == (False, False)
    assert daemon._wiki_synced_mtime == daemon._file_tree_mtime()
