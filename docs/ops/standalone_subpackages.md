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
from pathlib import Path
from src.agents import LLMAdapter, ReActAgent, TurnBudget
from src.agents.interfaces import AgentUIBridge
from src.core.paths import WORKSPACE_ROOT
from src.memory import MemoryScribe
from src.tools import ToolRegistry, discover_builtin_tools

class HeadlessBridge(AgentUIBridge):
    """Minimal synchronous event sink for headless or CI runs."""
    def info(self, msg: str) -> None: print(f"[INFO] {msg}")
    def warn(self, msg: str) -> None: print(f"[WARN] {msg}")
    def error(self, msg: str) -> None: print(f"[ERROR] {msg}")
    def update_status(self, state=None, tps=None) -> None: pass
    def set_turn(self, turn_id: str, skill: str) -> None: pass
    def update_tool_budget(self, used: int, total: int) -> None: pass

workspace = Path("/path/to/project")
scribe = MemoryScribe(workspace, session_id="headless_run_01")
registry = ToolRegistry()
discover_builtin_tools(registry)

llm = LLMAdapter()
agent = ReActAgent(
    llm=llm,
    ui=HeadlessBridge(),
    scribe=scribe,
    tool_registry=registry,
)

# Run turn
result = agent.run_turn("Audit src/core/paths.py for hardcoded paths")
print(result)
```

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

# Find references across polyglot codebase
refs = manager.find_references("ToolRegistry")
for ref in refs:
    print(f"{ref.file}:{ref.line} -> {ref.context}")

# Outline symbols in a specific source file
outline = manager.get_outline("src/core/probes.py")
print(outline)
```

---

## 3. Sandboxed Tool Execution (`src.tools`)

Register custom functions into Citrine's rigid XML/JSON tool validation and execution sandbox.

```python
from pydantic import BaseModel, Field
from src.tools import ToolRegistry, toolbox

registry = ToolRegistry()

class DeployParams(BaseModel):
    environment: str = Field(description="Target environment: staging or prod")
    dry_run: bool = Field(default=True, description="Dry run mode flag")

@toolbox.tool(
    name="deploy_service",
    description="Deploy microservice to cluster",
    parameters=DeployParams,
)
def deploy_service(environment: str, dry_run: bool = True) -> str:
    return f"Deployed to {environment} (dry_run={dry_run})"

# Discover and register
registry.register("deploy_service", deploy_service)
```

---

## 4. Memory & Turn Rollback Engine (`src.memory`)

Embed Citrine's transaction-safe memory scribe, SQLite session index, and Git turn rollback engine.

```python
from pathlib import Path
from src.memory import MemoryScribe, list_disk_sessions, rollback_turn_state

workspace = Path("./")

# List all sessions and turn counts
sessions = list_disk_sessions(workspace)
for s in sessions:
    print(f"Session {s['id']} ({s['title']}) - {s['turn_count']} turns")

# Rollback a session to a prior turn checkpoint
rollback_turn_state(
    workspace_root=workspace,
    session_id="20261001_120000",
    target_turn=2,
)
```
