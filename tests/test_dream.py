# Citrine v0.1.5
# tests/test_dream.py
# Version: 1
import asyncio
from pathlib import Path
import sys

from src.daemon import IdleDaemon
from src.agents.dream_loop import DreamLoop

async def main():
    daemon = IdleDaemon()
    sessions = daemon.get_unconsolidated_sessions()
    print(f"Unconsolidated sessions found: {[s.name for s in sessions]}")
    
    if not sessions:
        print("No unconsolidated sessions. Creating a dummy session for testing...")
        session_dir = daemon.workspace_root / ".citrine" / "sessions" / "test_session_123"
        session_dir.mkdir(parents=True, exist_ok=True)
        (session_dir / "turns").mkdir(parents=True, exist_ok=True)
        
        # We need a valid session chronology, let's create a dummy turns log or similar if needed.
        # But wait, DreamLoop just reads what's there via MemoryScribe.
        
        sessions = [session_dir]
        
    print(f"Triggering dream on: {[s.name for s in sessions]}")
    loop = DreamLoop(daemon.workspace_root, daemon.install_dir)
    
    try:
        await loop.run(sessions)
        print("Dream loop completed successfully.")
    except Exception as e:
        print(f"Error during dream loop: {e}", file=sys.stderr)
        raise

if __name__ == "__main__":
    asyncio.run(main())
