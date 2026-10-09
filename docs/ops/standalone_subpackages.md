# Citrine Standalone Sub-Package Guide

How to embed Citrine subsystems (`core`, `intelligence`, `tools`, `memory`) in external applications without pulling monolithic UI or heavy wheel dependencies.

---

## 1. Minimal Core Agent Loop

Embed the pure ReAct agent loop in a headless automation script, CI runner, or background worker.

### Installation

```bash
pip install citrine
```

### Headless Agent Execution

```python
import asyncio
from datetime import datetime
from pathlib import Path
from src.agents import LLMAdapter, ReActAgent
from src.agents.interfaces import AgentUIBridge
from src.agents.prompt_builder import PromptBuilder
from src.agents.session_log import SessionLog
from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT
from src.memory import MemoryScribe
from src.tools.registry import discover_builtin_tools, registry

# Register built-in tools into the global registry
discover_builtin_tools()


class HeadlessBridge(AgentUIBridge):
    """Minimal event sink for headless or CI runs."""
    def info(self, msg: str) -> None: print(f"[INFO] {msg}")
    def warn(self, msg: str) -> None: print(f"[WARN] {msg}")
    def error(self, msg: str) -> None: print(f"[ERROR] {msg}")
    def update_status(self, state=None, tps=None) -> None: pass
    def set_turn(self, turn_id: str, skill: str) -> None: pass
    def update_tool_budget(self, used: int, total: int) -> None: pass
    def prepare_turn(self, turn_number: int = 0) -> None: pass
    def present_turn_response(self, content: str, title: str = "Agent", next_steps=None, telemetry=None) -> None:
        print(content)
    def end_work_group(self) -> None: pass
    async def wait_for_approval(self, tool_call_id: str) -> str: return "reject"  # unattended runs refuse gated tools


scribe = MemoryScribe(WORKSPACE_ROOT, session_id="headless_run_01")
llm = LLMAdapter()
agent = ReActAgent(llm=llm, ui=HeadlessBridge(), scribe=scribe, tool_registry=registry)

# Build session log and append the user prompt
session_log = SessionLog()
session_log.append(
    "user",
    "Audit src/core/paths.py for hardcoded paths",
    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    1,
)


async def run():
    await agent.execute_turn(
        session_log=session_log,
        prompt_builder=PromptBuilder(),
        turn_count=1,
        workspace_root=WORKSPACE_ROOT,
        install_dir=INSTALL_DIR,
    )


asyncio.run(run())
```

`AgentUIBridge` is a `Protocol`, so the bridge above inherits no-op defaults for every method it does not override (streaming, tool-call rendering, and so on). `wait_for_approval` is the exception worth overriding. `run_bash_command`, `run_python_snippet`, file edits, and MCP tools are gated, and a bridge that returns anything other than `"approve"` (or an `ApprovalDecision`) rejects them. Return `"approve"` only in a sandbox you trust, or turn off `agent.gate_file_edits` and `agent.gate_mcp_tools` in config.

---

## 2. AST Code Intelligence (`src.intelligence`)

Use Citrine's polyglot tree-sitter AST indexer as an isolated library for static analysis and symbol resolution across Python, TypeScript, Rust, Go, and C/C++.

### Installation

```bash
pip install citrine[intelligence]
```

### Symbol Resolution & AST Queries

```python
from pathlib import Path
from src.intelligence import ASTManager

manager = ASTManager(workspace_root=Path("./"))

# Find every definition and reference of a class across the codebase
print(manager.find_class_references("ToolRegistry"))

# Outline all symbols in a specific source file
print(manager.get_file_outline("src/core/probes.py"))

# Whole-project overview (caps at 8,000 chars)
print(manager.get_project_outline())
```

---

## 3. Sandboxed Tool Execution (`src.tools`)

Register custom functions into Citrine's rigid XML/JSON tool validation and execution sandbox.

```python
from typing import Annotated
from pydantic import Field
from src.tools import toolbox

# @toolbox.tool() registers directly to the global toolbox.
# Schema derives from Annotated type hints on the function signature.
@toolbox.tool(
    name="deploy_service",
    description="Deploy microservice to cluster",
)
async def deploy_service(
    environment: Annotated[str, Field(description="Target environment: staging or prod")],
    dry_run: Annotated[bool, Field(description="Dry run mode flag")] = True,
) -> str:
    return f"Deployed to {environment} (dry_run={dry_run})"
```

---

## 4. Memory & Turn Rollback Engine (`src.memory`)

Embed Citrine's transaction-safe memory scribe, SQLite session index, and Git turn rollback engine.

```python
from pathlib import Path
from src.memory import DatabaseManager, MemoryScribe, list_disk_sessions, rollback_turn_state

workspace = Path("./")

# List all sessions and turn counts
sessions = list_disk_sessions(workspace)
for s in sessions:
    print(f"Session {s.id} ({s.title}) - {s.turn_count} turns")

# Search turns with SQLite FTS5
db = DatabaseManager(workspace)
search_res = await db.search_turns("refactor paths")
for turn in search_res.results:
    print(f"Turn {turn.turn_id} ({turn.timestamp}): {turn.snippet}")

# Rollback a session to a prior turn checkpoint
rollback_turn_state(
    workspace_root=workspace,
    session_id="20261001_120000",
    target_turn=2,
)
```
