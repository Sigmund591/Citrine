# Citrine v0.5.0
# tests/tui/test_phase3_caching.py
import sys
from pathlib import Path
from unittest.mock import MagicMock, Mock, PropertyMock, patch

# Ensure the root dir is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from typing import Any, cast

from src.tui.widgets.session_panel import SessionPanel


class DummyApp:
    _cached_murmurs: list[str] | None

    def __init__(self):
        self._status_bar = Mock()
        self._status_bar.state = "Idle"
        self._last_activity_time = 0.0
        self._timeline = Mock()
        self.ui_bridge = Mock()


from src.tui.controllers.murmur_controller import MurmurController


def test_murmur_yaml_caching(tmp_path: Path):
    """Verify that MurmurController caches the loaded murmurs yaml."""
    app = DummyApp()
    controller = MurmurController(cast(Any, app), install_dir=tmp_path)

    with patch("src.core.config.get") as mock_cfg:
        mock_cfg.side_effect = lambda key, default: {
            "murmurs.enabled": True,
            "murmurs.idle_threshold": 10,
        }.get(key, default)

        # Make the yaml file
        citrine_dir = tmp_path / ".citrine"
        citrine_dir.mkdir(parents=True, exist_ok=True)
        murmurs_file = citrine_dir / "murmurs.yaml"
        murmurs_file.write_text("murmurs:\n  - Murmur 1\n  - Murmur 2\n", encoding="utf-8")

        # First execution
        controller.check_ambient()
        assert controller._cached_murmurs == ["Murmur 1", "Murmur 2"]

        # Modify cached murmurs to verify it reads from cache instead of disk
        controller._cached_murmurs = ["Cached Murmur"]
        murmurs_file.write_text("murmurs:\n  - New Murmur\n", encoding="utf-8")

        # Second execution
        controller.check_ambient()
        assert controller._cached_murmurs == ["Cached Murmur"]


def test_session_title_caching():
    """Verify that SessionPanel caches session titles after the first turn exists."""
    workspace_root = MagicMock()
    
    target: Any = "textual.widget.Widget.app"
    with patch(target, new_callable=PropertyMock) as mock_app_prop:
        mock_app = Mock()
        mock_app.session_id = "20260704_120000"
        mock_app_prop.return_value = mock_app

        panel = SessionPanel(workspace_root=workspace_root)
        
        # Mock query_one
        session_list_mock = Mock()
        title_widget_mock = Mock()
        
        def query_one_mock(selector: Any, expect_type: Any = None) -> Any:
            if selector == "#session-list":
                return session_list_mock
            elif selector == ".session-panel-title":
                return title_widget_mock
            return Mock()
            
        panel.query_one = query_one_mock  # type: ignore
        
        # Mock sessions directory
        sessions_dir_mock = MagicMock()
        sessions_dir_mock.exists.return_value = True
        sessions_dir_mock.resolve.return_value = sessions_dir_mock
        
        # Create session directory mocks
        s1 = MagicMock()
        s1.name = "20260704_100000" # older session
        s1.is_dir.return_value = True
        
        sessions_dir_mock.iterdir.return_value = [s1]
        workspace_root.__truediv__.return_value.__truediv__.return_value = sessions_dir_mock
        
        turns_dir_mock = MagicMock()
        turns_dir_mock.exists.return_value = True
        
        turn_file_mock = MagicMock()
        turn_file_mock.exists.return_value = True
        turn_file_mock.read_text.return_value = "**User Goal:** This is the cached goal\n"
        
        # Helper to simulate Path structure on s1
        def side_effect(part):
            if part == "turns":
                return turns_dir_mock
            return s1

        turns_dir_mock.glob.return_value = [turns_dir_mock]
        turns_dir_mock.__truediv__.return_value = turn_file_mock
        s1.__truediv__.side_effect = side_effect
        
        # For relative time converting
        with patch("src.tui.widgets.session_panel._relative_time", return_value="1h ago"), \
             patch("textual.widgets.Static.update"), \
             patch("textual.containers.VerticalScroll.mount"), \
             patch("textual.containers.VerticalScroll.remove_children"):
            
            # First execution
            panel.load_sessions()
            
            # Title should be extracted and cached
            assert s1.name in panel._title_cache
            assert panel._title_cache[s1.name] == "This is the cached goal"
            
            # If we change the cache value, it should be used instead of reading files
            panel._title_cache[s1.name] = "Manually Changed Goal"
            
            # Modify the mock to throw error on read_text to ensure file is NOT read
            turn_file_mock.read_text.side_effect = Exception("Should not be called")
            
            # Second execution
            panel.load_sessions()
            
            # The title cache was used
            assert panel._title_cache[s1.name] == "Manually Changed Goal"
