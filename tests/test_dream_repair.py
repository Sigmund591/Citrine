import pytest
import asyncio
from pathlib import Path
from src.agents.dream_loop import DreamLoop, DreamResult, LibrarianResult
from src.daemon import IdleDaemon

@pytest.mark.asyncio
async def test_dream_result_empty_handling(tmp_path):
    # Setup mock workspace
    workspace = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    sessions_dir = workspace / ".citrine" / "sessions"
    session1 = sessions_dir / "sess1"
    session1.mkdir(parents=True, exist_ok=True)
    (session1 / "turns").mkdir(parents=True, exist_ok=True)
    
    # Create DreamLoop
    loop = DreamLoop(workspace, install_dir)
    
    # Mock _call_with_tools to simulate empty output (no tools called)
    async def mock_call(*args, **kwargs):
        return []
    loop._call_with_tools = mock_call
    
    result = await loop.run([session1])
    
    assert isinstance(result, DreamResult)
    assert session1 in result.empty_sessions
    assert session1 not in result.successful_sessions
    assert session1 not in result.failed_sessions

@pytest.mark.asyncio
async def test_librarian_result_partial_promotion(tmp_path):
    workspace = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    
    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "librarian.md").write_text("dummy prompt", encoding="utf-8")
    
    loop = DreamLoop(workspace, install_dir)
    
    # Create staging files
    staging_dir = loop.memory_dir / "domain"
    staging_dir.mkdir(parents=True, exist_ok=True)
    file1 = staging_dir / "file1.md"
    file1.write_text("dummy", encoding="utf-8")
    
    # Mock _call_with_tools to simulate extracting 1 file
    async def mock_call(*args, **kwargs):
        return [
            {
                "name": "promote_memory_artifact",
                "args": {
                    "destination": "domain",
                    "filename": "new_artifact.md",
                    "content": "new content",
                    "source_staging_files": ["domain/file1.md"]
                }
            }
        ]
    loop._call_with_tools = mock_call
    
    result = None
    try:
        result = await loop.run_librarian([file1])
    except Exception as e:
        print(f"EXCEPTION: {e}")
    
    assert isinstance(result, LibrarianResult)
    assert file1 in result.promoted_files
    assert len(result.created_artifacts) == 1
    assert result.created_artifacts[0].name == "new_artifact.md"

def test_daemon_idle_status_callback():
    events = []
    def mock_cb(event):
        events.append(event)
        
    daemon = IdleDaemon(status_callback=mock_cb)
    # The actual execution of the daemon is complex to unit test synchronously without mocking asyncio.sleep
    # We just ensure the callback is set correctly.
    assert daemon._status_callback is not None
