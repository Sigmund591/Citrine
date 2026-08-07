# Citrine v0.2.0
# tests/test_phase3_caching.py
import sys
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch, PropertyMock

# Ensure the root dir is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import CitrineOS
from src.ui.widgets.session_panel import SessionPanel

from typing import cast, Any

class DummyApp:
    _cached_murmurs: list[str] | None

    def __init__(self):
        self._status_bar = Mock()
        self._status_bar.state = "Idle"
        self._last_activity_time = 0.0
        self._timeline = Mock()
        self.ui_bridge = Mock()


def test_murmur_yaml_caching():
    """Verify that _check_ambient_murmur caches the loaded murmurs yaml."""
    app = DummyApp()

    # Mock yaml module or file exists checking
    with patch("main.citrine_config") as mock_cfg, \
         patch("main.os.environ.get") as mock_env, \
         patch("main.CITRINE_INSTALL_DIR") as mock_dir:
        
        mock_cfg.get.side_effect = lambda key, default: {
            "murmurs.enabled": True,
            "murmurs.idle_threshold": 10,
        }.get(key, default)
        
        mock_env.return_value = "false"
        
        # Make the yaml file mock
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_dir.__truediv__.return_value.__truediv__.return_value = mock_path
        
        # Mock open
        mock_data = {"murmurs": ["Murmur 1", "Murmur 2"]}
        with patch("builtins.open") as mock_open, \
             patch("yaml.safe_load", return_value=mock_data):
            
            # First execution
            CitrineOS._check_ambient_murmur(cast(CitrineOS, app))
            
            # The app instance should now have _cached_murmurs
            assert hasattr(app, "_cached_murmurs")
            assert app._cached_murmurs == ["Murmur 1", "Murmur 2"]
            
            # Modify cached murmurs to verify it reads from cache instead of open
            app._cached_murmurs = ["Cached Murmur"]
            
            # Reset open call mock count
            mock_open.reset_mock()
            
            # Second execution
            CitrineOS._check_ambient_murmur(cast(CitrineOS, app))
            
            # Ensure open was NOT called again
            mock_open.assert_not_called()


def test_session_title_caching():
    """Verify that SessionPanel caches session titles after the first turn exists."""
    workspace_root = MagicMock()
    
    with patch("textual.widget.Widget.app", new_callable=PropertyMock) as mock_app_prop:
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
        with patch("src.ui.widgets.session_panel._relative_time", return_value="1h ago"), \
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
