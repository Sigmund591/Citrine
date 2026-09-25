# Citrine v0.3.0
# web/session.py
# Purpose: Per-WebSocket session state — mirrors the runtime objects that
#          CitrineOS.__init__ + on_mount create, without any Textual dependency.
#

import asyncio
import json
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from src.core.boot import setup_environment

setup_environment()

from src.agents.agent_loop import ReActAgent  # noqa: E402
from src.agents.session_log import SessionLog  # noqa: E402
from src.core import config as citrine_config  # noqa: E402
from src.core.checkpoint import checkpoint_mgr  # noqa: E402
from src.kernel.kernel_adapter import KernelAdapter  # noqa: E402
from src.kernel.prompt_builder import PromptBuilder  # noqa: E402
from src.memory.memory_scribe import MemoryScribe  # noqa: E402
from web.bridge import WebUIBridge  # noqa: E402

logger = logging.getLogger("citrine.web.session")

# Resolved once at import time — same as main.py's module-level constants.
CITRINE_INSTALL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = Path.cwd().resolve()


def _relative_time(session_name: str) -> str:
    """Convert a session ID (YYYYMMDD_HHMMSS) to a relative time string."""
    try:
        dt = datetime.strptime(session_name, "%Y%m%d_%H%M%S")
        now = datetime.now()
        delta = now - dt

        if delta.days > 30:
            months = delta.days // 30
            return f"{months}mo ago"
        elif delta.days > 0:
            return f"{delta.days}d ago"
        elif delta.seconds > 3600:
            hours = delta.seconds // 3600
            return f"{hours}h ago"
        elif delta.seconds > 60:
            minutes = delta.seconds // 60
            return f"{minutes}m ago"
        else:
            return "just now"
    except ValueError:
        return session_name


def reconstruct_turns_from_events(events: list[Any]) -> list[dict]:
    """Convert raw session events (TurnEvent or dict) into the Turn structure expected by the Web UI."""
    turns: dict[int, dict] = {}
    tool_args: dict[str, dict] = {}

    for raw_event in events:
        if hasattr(raw_event, "to_dict"):
            event = raw_event.to_dict()
        elif isinstance(raw_event, dict):
            event = raw_event
        else:
            continue

        turn_num = event.get("turn", 1)
        if turn_num not in turns:
            turns[turn_num] = {
                "turnNumber": turn_num,
                "userMessage": "",
                "workGroup": {"blocks": [], "finalized": True},
                "response": None,
            }
        turn = turns[turn_num]
        kind = event.get("kind")
        content = event.get("content", "")

        if kind == "user":
            if content.strip().startswith("<system_notice>"):
                clean_text = re.sub(r"^<system_notice>\n?", "", content.strip())
                clean_text = re.sub(r"\n?</system_notice>$", "", clean_text)
                turn["workGroup"]["blocks"].append({
                    "kind": "notice",
                    "text": clean_text,
                    "level": "info",
                })
            else:
                turn["userMessage"] = content

        elif kind == "assistant":
            thinking = event.get("thinking")
            if not thinking and "<think>" in content and "</think>" in content:
                think_match = re.search(r"<think>([\s\S]*?)</think>", content)
                if think_match:
                    thinking = think_match.group(1).strip()
                    content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()

            if thinking and str(thinking).strip():
                thinking_text = str(thinking).strip()
                already_has_thinking = any(
                    b.get("kind") == "thinking" and b.get("content") == thinking_text
                    for b in turn["workGroup"]["blocks"]
                )
                if not already_has_thinking:
                    turn["workGroup"]["blocks"].append({
                        "kind": "thinking",
                        "title": "Thinking",
                        "content": thinking_text,
                        "finalized": True,
                    })

            tool_calls = event.get("tool_calls", []) or []
            has_final_answer = False
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                args_str = fn.get("arguments", "{}")
                try:
                    args = json.loads(args_str) if isinstance(args_str, str) else args_str
                except Exception:
                    args = {}
                if name == "final_answer":
                    has_final_answer = True
                    turn["response"] = {
                        "content": args.get("content", ""),
                        "title": "Citrine",
                        "nextSteps": args.get("next_steps", []),
                    }
                else:
                    target = (
                        args.get("path")
                        or args.get("command")
                        or args.get("query")
                        or args.get("action")
                        or ""
                    )
                    tc_id = tc.get("id", "")
                    if tc_id:
                        tool_args[tc_id] = args if isinstance(args, dict) else {}
                    turn["workGroup"]["blocks"].append({
                        "kind": "tool",
                        "toolCallId": tc_id,
                        "name": name,
                        "target": str(target),
                        "stdout": "",
                        "status": "success",
                    })

            if content.strip() and not has_final_answer:
                if not tool_calls:
                    if turn["response"] is None:
                        turn["response"] = {
                            "content": content,
                            "title": "Citrine",
                            "nextSteps": [],
                        }
                    elif not turn["response"].get("content"):
                        turn["response"]["content"] = content
                else:
                    turn["workGroup"]["blocks"].append({
                        "kind": "agent",
                        "title": "Citrine",
                        "style": "default",
                        "content": content,
                        "finalized": True,
                    })
            elif content.strip() and has_final_answer and turn["response"] is None:
                turn["response"] = {
                    "content": content,
                    "title": "Citrine",
                    "nextSteps": [],
                }

        elif kind == "tool":
            tc_id = str(event.get("tool_call_id") or "")
            t_name = event.get("name")
            if t_name != "final_answer":
                matched = False
                for b in turn["workGroup"]["blocks"]:
                    if b.get("kind") == "tool" and b.get("toolCallId") == tc_id:
                        b["stdout"] = content
                        is_err = "[TOOL ERROR]" in content or "<error>" in content or "[TOOL SKIPPED]" in content
                        b["status"] = "error" if is_err else "success"

                        tool_name = b.get("name") or t_name
                        if tool_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                            is_rejected = "[TOOL SKIPPED]" in content
                            diff = None
                            diff_match = re.search(r"```diff\n([\s\S]*?)\n```", content)
                            if diff_match:
                                diff = diff_match.group(1)
                            elif tool_name == "write_file" and "[SYSTEM SUCCESS: NEW FILE" in content:
                                if not b["target"].endswith("new !"):
                                    b["target"] = f"{b['target']} new !".strip()
                                file_body = re.sub(
                                    r"^\[SYSTEM SUCCESS: NEW FILE[^\]]*\]\s*",
                                    "",
                                    content,
                                    flags=re.IGNORECASE,
                                )
                                diff = "".join(f"+{line}\n" for line in file_body.splitlines())

                            b["approval"] = {
                                "arguments": tool_args.pop(tc_id, {}),
                                "decision": "rejected" if is_rejected else "approved",
                                "diff": diff,
                            }
                        else:
                            tool_args.pop(tc_id, None)
                        matched = True
                        break
                if not matched and t_name:
                    is_err = "[TOOL ERROR]" in content or "<error>" in content or "[TOOL SKIPPED]" in content
                    tool_block: dict[str, Any] = {
                        "kind": "tool",
                        "toolCallId": tc_id,
                        "name": t_name,
                        "target": "",
                        "stdout": content,
                        "status": "error" if is_err else "success",
                    }
                    if t_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                        is_rejected = "[TOOL SKIPPED]" in content
                        diff = None
                        diff_match = re.search(r"```diff\n([\s\S]*?)\n```", content)
                        if diff_match:
                            diff = diff_match.group(1)
                        tool_block["approval"] = {
                            "arguments": tool_args.pop(tc_id, {}),
                            "decision": "rejected" if is_rejected else "approved",
                            "diff": diff,
                        }
                    turn["workGroup"]["blocks"].append(tool_block)

        elif kind == "system_notice":
            level = event.get("level")
            if not level:
                if "[TURN ABORTED]" in content or "FAILED" in content:
                    level = "error"
                elif "warning" in content.lower() or "stagnant" in content.lower() or "budget" in content.lower():
                    level = "warning"
                else:
                    level = "info"
            clean_text = re.sub(r"^<system_notice>\n?", "", content.strip())
            clean_text = re.sub(r"\n?</system_notice>$", "", clean_text)
            turn["workGroup"]["blocks"].append({
                "kind": "notice",
                "text": clean_text,
                "level": level,
            })

    return list(turns.values())


_SESSION_TITLE_CACHE: dict[str, str] = {}


def clear_session_title_cache() -> None:
    """Clear the in-memory cache of session titles."""
    _SESSION_TITLE_CACHE.clear()


def list_sessions(workspace_root: Path) -> list[dict]:
    """List all available sessions with metadata, sorted newest first."""
    sessions_dir = workspace_root / ".citrine" / "sessions"
    if not sessions_dir.exists():
        return []

    result = []
    session_dirs = sorted(
        [d for d in sessions_dir.iterdir() if d.is_dir()],
        key=lambda x: x.name,
        reverse=True,
    )

    for s in session_dirs:
        turns_dir = s / "turns"
        turn_count = 0
        if s.name in _SESSION_TITLE_CACHE:
            title = _SESSION_TITLE_CACHE[s.name]
            if turns_dir.exists():
                turn_count = sum(1 for e in turns_dir.iterdir() if e.name.startswith("turn_"))
        else:
            title = s.name
            if turns_dir.exists():
                turns = sorted(list(turns_dir.glob("turn_*")))
                turn_count = len(turns)
                if turns:
                    # 1. Primary: extract first user message from chat_history.json
                    for t in reversed(turns):
                        ch_file = t / "chat_history.json"
                        if ch_file.exists():
                            try:
                                data = json.loads(ch_file.read_text(encoding="utf-8"))
                                for ev in data.get("events", []):
                                    if ev.get("kind") == "user" and ev.get("content"):
                                        prompt_text = " ".join(ev["content"].strip().split())
                                        if prompt_text and prompt_text.lower() != "chat":
                                            title = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
                                            break
                                if title != s.name:
                                    break
                            except Exception:
                                pass

                    # 2. Fallback: parse turn.md User Goal if chat_history didn't yield a title
                    if title == s.name:
                        for t in turns:
                            first_turn_md = t / "turn.md"
                            if first_turn_md.exists():
                                try:
                                    content = first_turn_md.read_text(encoding="utf-8")
                                    goal_match = re.search(r"\*\*User Goal:\*\*\s*(.*)", content)
                                    if goal_match:
                                        goal = " ".join(goal_match.group(1).strip().split())
                                        if goal and goal.lower() != "chat":
                                            title = goal[:60] + ("…" if len(goal) > 60 else "")
                                            break
                                except Exception:
                                    pass

            if title != s.name:
                _SESSION_TITLE_CACHE[s.name] = title

        created_at = s.name
        try:
            dt = datetime.strptime(s.name, "%Y%m%d_%H%M%S")
            created_at = dt.isoformat()
        except ValueError:
            pass

        result.append({
            "id": s.name,
            "title": title,
            "relative_time": _relative_time(s.name),
            "turn_count": turn_count,
            "created_at": created_at,
        })

    return result


def load_session_history(workspace_root: Path, session_id: str) -> list[dict]:
    """Load and reconstruct turns for a session from disk."""
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    session_dir = (sessions_dir / session_id).resolve()

    if not session_dir.is_relative_to(sessions_dir) or not session_dir.exists():
        return []

    turns_dir = session_dir / "turns"
    if not turns_dir.exists():
        return []

    turns = sorted(list(turns_dir.glob("turn_*")))
    if not turns:
        return []

    history_file = None
    for turn_dir in reversed(turns):
        candidate = turn_dir / "chat_history.json"
        if candidate.exists():
            history_file = candidate
            break

    if not history_file:
        return []

    try:
        session_log = SessionLog.from_disk(history_file)
        return reconstruct_turns_from_events(session_log.events)
    except Exception as e:
        logger.error("Failed to load session history for %s: %s", session_id, e)
        return []


def delete_session(workspace_root: Path, session_id: str) -> bool:
    """Safely delete a session directory from disk."""
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    target_dir = (sessions_dir / session_id).resolve()

    if not target_dir.is_relative_to(sessions_dir):
        raise ValueError("Path traversal attempt detected")

    if not target_dir.exists():
        return False

    shutil.rmtree(target_dir)
    _SESSION_TITLE_CACHE.pop(session_id, None)
    return True


def get_memory_metrics(workspace_root: Path) -> dict:
    """Calculate line counts and document counts from the memory subsystem."""
    mem_dir = workspace_root / ".citrine" / "memory"
    index_lines = 0
    user_lines = 0
    docs_count = 0

    idx_file = mem_dir / "MEMORY.md"
    if idx_file.exists():
        try:
            with open(idx_file, "r", encoding="utf-8") as f:
                index_lines = sum(1 for _ in f)
        except Exception:
            pass

    user_file = mem_dir / "USER.md"
    if user_file.exists():
        try:
            with open(user_file, "r", encoding="utf-8") as f:
                user_lines = sum(1 for _ in f)
        except Exception:
            pass

    domain_dir = mem_dir / "domain"
    if domain_dir.exists():
        docs_count += len(list(domain_dir.glob("*.md")))

    tools_dir = mem_dir / "tools"
    if tools_dir.exists():
        docs_count += len(list(tools_dir.glob("*.md")))

    return {
        "index_lines": index_lines,
        "user_lines": user_lines,
        "docs_count": docs_count,
    }


def get_system_info(workspace_root: Path | None = None, install_dir: Path | None = None) -> dict:
    """Retrieve system identity, murmurs, skills, and tools for dashboard/inspector."""
    import yaml

    if workspace_root is None:
        workspace_root = Path.cwd()
    if install_dir is None:
        install_dir = workspace_root

    # Murmurs
    murmurs_file = workspace_root / ".citrine" / "murmurs.yaml"
    if not murmurs_file.exists():
        murmurs_file = install_dir / ".citrine" / "murmurs.yaml"

    murmurs: list[str] = []
    if murmurs_file.exists():
        try:
            raw = yaml.safe_load(murmurs_file.read_text(encoding="utf-8"))
            if raw and isinstance(raw, dict) and "murmurs" in raw:
                for m in raw["murmurs"]:
                    cleaned = re.sub(r"\[/?dim\]|[✦⚙⚡✿]", "", m).strip()
                    if cleaned:
                        murmurs.append(cleaned)
        except Exception as e:
            logger.error("Failed to load murmurs: %s", e)

    if not murmurs:
        murmurs = ["Citrine is ready. Standing by for instructions."]

    # Skills
    skills: list[str] = []
    skills_dir = workspace_root / "skills"
    if skills_dir.exists():
        skills = sorted(list({p.parent.name for p in skills_dir.rglob("SKILL.md")}))
        if not skills:
            skills = sorted([p.name for p in skills_dir.iterdir() if p.is_dir()])

    # Tools (omit final_answer from user capabilities display)
    from src.tools.tool_executor import registry
    registry.discover_builtin_tools()
    tools = sorted([t for t in registry.unlocked_tools if t != "final_answer"])
    disabled_tools = sorted([t for t in registry.disabled_tools if t != "final_answer"])
    disabled_skills = sorted(list(registry.disabled_skills))

    # Model
    model = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "Citrine")

    return {
        "model": model,
        "workspace": str(workspace_root),
        "workspace_name": workspace_root.name,
        "tools": tools,
        "skills": skills,
        "disabled_tools": disabled_tools,
        "disabled_skills": disabled_skills,
        "murmurs": murmurs,
        "memory": get_memory_metrics(workspace_root),
    }


async def get_pulled_models() -> list[dict[str, Any]]:
    """Query backends configured in config.yaml and local Ollama instance for models."""
    import httpx
    citrine_config.reload()
    current_model = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "qwen3.5_9b_citrine:latest")
    active_backend = citrine_config.get("kernel.active_backend") or citrine_config.get("kernel.backend", "ollama")
    models: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    # 1. Configured backends models
    backends_cfg = citrine_config.get("kernel.backends", {})
    if isinstance(backends_cfg, dict):
        for backend_name, b_info in backends_cfg.items():
            if not isinstance(b_info, dict):
                continue
            configured_models = b_info.get("models", [])
            if isinstance(configured_models, list):
                for m in configured_models:
                    if not isinstance(m, str) or not m.strip():
                        continue
                    m_name = m.strip()
                    key = (m_name, backend_name)
                    if key not in seen:
                        seen.add(key)
                        models.append({
                            "name": m_name,
                            "backend": backend_name,
                            "size": "",
                            "family": backend_name,
                            "quantization": "",
                        })

    # 2. Query Ollama for pulled local models
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get("http://127.0.0.1:11434/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("models", []):
                    name = item.get("name") or item.get("model")
                    if not name:
                        continue
                    details = item.get("details", {})
                    family = details.get("family", "")
                    capabilities = item.get("capabilities", [])
                    if "embedding" in capabilities and "completion" not in capabilities:
                        continue
                    if "embed" in name.lower() or family.lower() == "nomic-bert":
                        continue

                    key = (name, "ollama")
                    if key not in seen:
                        seen.add(key)
                        models.append({
                            "name": name,
                            "backend": "ollama",
                            "size": details.get("parameter_size", ""),
                            "family": family or "ollama",
                            "quantization": details.get("quantization_level", ""),
                        })
    except Exception as e:
        logger.debug("Could not reach Ollama for pulled models: %s", e)

    # Ensure current model is present
    current_key = (current_model, active_backend)
    if current_key not in seen and not any(m["name"] == current_model for m in models):
        models.insert(0, {
            "name": current_model,
            "backend": active_backend,
            "size": "",
            "family": "active",
            "quantization": "",
        })

    return models


class WebSession:
    """Encapsulates all per-connection runtime state.

    Each browser tab that opens a WebSocket gets its own WebSession with
    independent KernelAdapter, MemoryScribe, SessionLog, and ReActAgent.
    This mirrors the TUI's single-session model but allows concurrency.
    """

    def __init__(self, session_id: Optional[str] = None) -> None:
        self.session_id = session_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        self.bridge = WebUIBridge()

        self.kernel = KernelAdapter()
        self.prompt_builder = PromptBuilder()
        self.session_log = SessionLog()
        self.turn_count = 1

        self.scribe: Optional[MemoryScribe] = None
        self.agent: Optional[ReActAgent] = None

        self._active_task: Optional[asyncio.Task] = None
        self._active_mode: str = "agent"

        # Session capability overrides — seed from global registry state so that
        # toggles survive page reloads / WebSocket reconnections.
        from src.tools.tool_executor import registry as _global_registry
        _global_registry.discover_builtin_tools()
        self.tool_registry = _global_registry
        self.disabled_tools: set[str] = set(_global_registry.disabled_tools)
        self.disabled_skills: set[str] = set(_global_registry.disabled_skills)

    async def initialize(self) -> None:
        """Async initialisation — must be called after __init__."""
        from src.tools.tool_executor import ToolExecutor, get_executor, registry

        try:
            self.tool_executor = get_executor()
        except RuntimeError:
            self.tool_executor = ToolExecutor(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        self.tool_registry = registry
        self.tool_registry.discover_builtin_tools()

        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        # If this is an existing session on disk, load its chat history
        if self.scribe.turns_dir.exists():
            turns = sorted(list(self.scribe.turns_dir.glob("turn_*")))
            for turn_dir in reversed(turns):
                history_file = turn_dir / "chat_history.json"
                if history_file.exists():
                    try:
                        self.session_log = SessionLog.from_disk(history_file)
                        if self.session_log.events:
                            self.turn_count = self.session_log.events[-1].turn
                            logger.info(
                                "Loaded %d events from disk for session %s (turn %d)",
                                len(self.session_log.events),
                                self.session_id,
                                self.turn_count,
                            )
                        break
                    except Exception as e:
                        logger.error("Failed to load chat_history.json for session %s: %s", self.session_id, e)

        self.tool_executor.bind_session(self.session_id, self.scribe)

        self.agent = ReActAgent(
            self.kernel,
            self.bridge,
            self.scribe,
            tool_registry=self.tool_registry,
            enable_tts=False,
        )

        from src.core.workspace import WorkspaceManager

        workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        workspace_mgr.ensure_critical_system_files()
        workspace_mgr.generate_local_index()
        workspace_mgr.update_master_index()

        await self.tool_registry.initialize(workspace_root=WORKSPACE_ROOT)
        logger.info("WebSession %s initialized", self.session_id)

    async def submit_message(self, user_input: str) -> None:
        """Submit a user message and run the agent turn."""
        assert self.agent is not None, "Session not initialized"

        if self.session_log.events:
            self.turn_count += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.session_log.append("user", user_input, timestamp, self.turn_count)

        self.bridge.update_status(state="Working")
        self.tool_registry.disabled_tools = set(self.disabled_tools)

        # Capture working-tree snapshot before agent turn execution
        checkpoint_mgr.create_checkpoint(WORKSPACE_ROOT, self.session_id, self.turn_count)

        try:
            await self.agent.execute_turn(
                session_log=self.session_log,
                prompt_builder=self.prompt_builder,
                turn_count=self.turn_count,
                workspace_root=WORKSPACE_ROOT,
                install_dir=CITRINE_INSTALL_DIR,
                active_mode=self._active_mode,
            )
        except asyncio.CancelledError:
            self.bridge.warn("Turn aborted by user.")
            raise
        except Exception as e:
            logger.error("Agent turn failed: %s", e, exc_info=True)
            self.bridge.error(f"System Error: {e}")
        finally:
            self.bridge.update_status(state="Idle")
            self.bridge._put({"type": "turn_complete"})

    def rollback_turn(self, target_turn: int) -> dict[str, Any]:
        """Rollback workspace modifications made during and after target_turn.

        Restores modified/deleted files to their pre-turn state and removes
        newly added files. Truncates session log events and turn directories.
        """
        self.abort()

        # 1. Rollback workspace files via git checkpoint manager
        reverted_files = checkpoint_mgr.rollback_to_checkpoint(
            WORKSPACE_ROOT, self.session_id, target_turn
        )

        # 2. Truncate in-memory session log events
        self.session_log.events = [
            e for e in self.session_log.events if getattr(e, "turn", 1) < target_turn
        ]

        # 3. Truncate turn directories and persisted chat_history.json
        if self.scribe and self.scribe.turns_dir.exists():
            turns_dirs = sorted(self.scribe.turns_dir.glob("turn_*"))
            for t_dir in turns_dirs:
                ch_file = t_dir / "chat_history.json"
                if ch_file.exists():
                    try:
                        s_log = SessionLog.from_disk(ch_file)
                        max_t = max((e.turn for e in s_log.events), default=0)
                        if max_t >= target_turn:
                            shutil.rmtree(t_dir, ignore_errors=True)
                    except Exception as e:
                        logger.warning("Error inspecting turn dir %s during rollback: %s", t_dir, e)

            # Re-save truncated session_log into the most recent remaining turn directory if one exists
            remaining_turns = sorted(self.scribe.turns_dir.glob("turn_*"))
            if remaining_turns:
                latest_dir = remaining_turns[-1]
                ch_file = latest_dir / "chat_history.json"
                try:
                    import orjson
                    ch_file.write_bytes(
                        orjson.dumps(self.session_log.to_disk(), option=orjson.OPT_INDENT_2)
                    )
                except Exception as e:
                    logger.warning("Failed to update chat_history.json in %s: %s", latest_dir, e)

        # 4. Reset turn_count
        self.turn_count = max(1, target_turn - 1)

        # 5. Reconstruct new turns list and broadcast turn_rollback
        new_turns = reconstruct_turns_from_events(self.session_log.events)
        self.bridge._put({
            "type": "turn_rollback",
            "target_turn": target_turn,
            "turns": new_turns,
            "reverted_files": reverted_files,
        })

        logger.info(
            "WebSession %s rolled back to turn %d (%d files reverted, %d turns remain)",
            self.session_id,
            target_turn,
            len(reverted_files),
            len(new_turns),
        )

        return {
            "success": True,
            "target_turn": target_turn,
            "turns": new_turns,
            "reverted_files": reverted_files,
        }

    def abort(self) -> None:
        """Cancel the active agent task if one is running."""
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            self._active_task = None
            self.bridge.warn("Action aborted by user.")
            self.bridge.update_status(state="Idle")

    def handle_command(self, command: str) -> bool:
        """Handle slash commands server-side. Returns True if handled."""
        cmd = command.strip().lower().split(maxsplit=1)[0]

        if cmd in ("/clear", "/c", "/cls"):
            self.session_log = SessionLog()
            self.turn_count = 1
            if self.scribe:
                try:
                    wm_file = self.scribe.session_dir / "working_memory.md"
                    if wm_file.exists():
                        wm_file.write_text("", encoding="utf-8")
                except Exception:
                    pass
            self.bridge.clear_timeline()
            self.bridge.info("Cognitive timeline cleared.")
            return True

        if cmd in ("/undo", "/u"):
            parts = command.strip().split()
            if len(parts) > 1 and parts[1].isdigit():
                target = int(parts[1])
            else:
                target = self.turn_count
                if self.session_log.events:
                    target = max((e.turn for e in self.session_log.events), default=1)
            res = self.rollback_turn(target)
            rev_count = len(res.get("reverted_files", []))
            self.bridge.info(f"Rolled back turn {target} ({rev_count} files reverted).")
            return True

        if cmd in ("/agent", "/a"):
            self._active_mode = "agent"
            self.bridge.info("Mode: Agent — full agentic execution with tools.")
            return True

        if cmd in ("/chat",):
            self._active_mode = "chat"
            self.bridge.info("Mode: Conversational — direct response, no tools.")
            return True

        if cmd in ("/plan", "/p"):
            self._active_mode = "plan"
            self.bridge.info("Mode: Planning — produce a structured plan before acting.")
            return True

        if cmd in ("/sidebar", "/sb"):
            self.bridge.toggle_sidebar()
            return True

        if cmd in ("/consolidate", "/cons"):
            try:
                if self.scribe is not None:
                    self.scribe.rebuild_index()
                    self.bridge.info("Memory index (MEMORY.md) consolidated.")
                else:
                    self.bridge.warn("Memory scribe unavailable.")
            except Exception as e:
                logger.error("Failed to consolidate memory index: %s", e)
                self.bridge.error(f"Consolidation failed: {e}")
            return True

        if cmd in ("/help", "/h", "/?"):
            help_text = (
                "Available Slash Commands:\n"
                "  /agent (or /a) - Switch to full agentic mode with tools\n"
                "  /chat - Switch to conversational mode without tools\n"
                "  /plan (or /p) - Switch to planning mode\n"
                "  /undo (or /u) [turn] - Rollback turn and restore workspace\n"
                "  /clear (or /c) - Clear timeline & turn counter\n"
                "  /sidebar (or /sb) - Toggle sessions sidebar\n"
                "  /consolidate (or /cons) - Rebuild MEMORY.md index from memory folders\n"
                "  /help (or /h, /?) - Show this command reference"
            )
            self.bridge.info(help_text)
            return True

        return False

    def set_model(self, model_name: str, backend: Optional[str] = None) -> None:
        """Switch active model and optionally backend for this session and update kernel configuration."""
        if not backend:
            backends_cfg = citrine_config.get("kernel.backends", {})
            if isinstance(backends_cfg, dict):
                for b_name, b_info in backends_cfg.items():
                    if isinstance(b_info, dict) and model_name in b_info.get("models", []):
                        backend = b_name
                        break

        if backend:
            self.kernel.set_backend(backend)

        self.kernel.config["citrine_model"] = model_name
        if self.agent:
            self.agent.citrine_model = model_name
            if hasattr(self.agent, "stream_handler"):
                self.agent.stream_handler.citrine_model = model_name
        kernel_cfg = citrine_config.raw().get("kernel")
        if isinstance(kernel_cfg, dict):
            kernel_cfg["citrine_model"] = model_name
            if backend:
                kernel_cfg["backend"] = backend
                kernel_cfg["active_backend"] = backend
        logger.info(
            "WebSession %s switched model to %s (backend: %s)",
            self.session_id,
            model_name,
            backend or self.kernel.backend,
        )

    def toggle_tool(self, name: str, enabled: bool) -> None:
        """Enable or disable a specific tool for this session."""
        if name == "final_answer":
            return
        if enabled:
            self.disabled_tools.discard(name)
            self.tool_registry.enable_tool(name)
        else:
            self.disabled_tools.add(name)
            self.tool_registry.disable_tool(name)

    def toggle_all_tools(self, enabled: bool) -> None:
        """Enable or disable all tools (preserving final_answer)."""
        if enabled:
            self.disabled_tools.clear()
            self.tool_registry.enable_all_tools()
        else:
            all_tools = {t for t in self.tool_registry.unlocked_tools if t != "final_answer"}
            self.disabled_tools = set(all_tools)
            self.tool_registry.disable_all_tools()

    def toggle_skill(self, name: str, enabled: bool) -> None:
        """Enable or disable a skill for this session."""
        if enabled:
            self.disabled_skills.discard(name)
            self.tool_registry.enable_skill(name)
            self._unlock_skill_tools(name)
        else:
            self.disabled_skills.add(name)
            self.tool_registry.disable_skill(name)

    def toggle_all_skills(self, enabled: bool, all_skills: list[str] | None = None) -> None:
        """Enable or disable all skills in bulk."""
        if enabled:
            self.disabled_skills.clear()
            self.tool_registry.enable_all_skills()
            if all_skills:
                for s in all_skills:
                    self._unlock_skill_tools(s)
        else:
            if all_skills:
                self.disabled_skills = set(all_skills)
            else:
                info = get_system_info()
                self.disabled_skills = set(info.get("skills", []))
            self.tool_registry.disable_all_skills(list(self.disabled_skills))

    def _unlock_skill_tools(self, skill_name: str) -> None:
        """Auto-unlock tools defined in a skill's allowed-tools without requiring an agent turn."""
        try:
            from src.tools.builtin.search_ops import _read_skills_manifest
            manifest = _read_skills_manifest()
            if isinstance(manifest, list):
                for s in manifest:
                    if str(s.get("name", "")).lower() == skill_name.lower():
                        rel_path = s.get("path", "")
                        if rel_path:
                            skill_file = CITRINE_INSTALL_DIR / "skills" / rel_path
                            if skill_file.exists():
                                content = skill_file.read_text(encoding="utf-8")
                                from src.core import workspace_manifest
                                tools_list = workspace_manifest.parse_skill_allowed_tools(content)
                                for t in tools_list:
                                    self.tool_registry.unlock_tool(t.strip())
                                    self.disabled_tools.discard(t.strip())
        except Exception as e:
            logger.debug("Could not auto-unlock tools for skill %s: %s", skill_name, e)

    async def shutdown(self) -> None:
        """Clean up session resources."""
        self.abort()
        try:
            if self.scribe and self.session_log.events:
                self.scribe.consolidate()
        except Exception as e:
            logger.error("Failed to consolidate session %s: %s", self.session_id, e)
        try:
            await self.tool_registry.shutdown()
        except Exception as e:
            logger.error("Failed to shutdown tool registry for %s: %s", self.session_id, e)
        logger.info("WebSession %s shut down", self.session_id)
