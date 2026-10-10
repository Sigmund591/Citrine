#!/usr/bin/env python3
# Citrine
# scripts/show_prompt.py
# Purpose: Inspect exactly what Citrine's LLM engine sees on Turn 1 (system prompt, stamped user telemetry, tool schemas, token budgets).

import argparse
import asyncio
import json
import shutil
import signal
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

# Prevent BrokenPipeError when output is piped to head, grep, or less
try:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
except (AttributeError, ValueError):
    pass

# Add project root to sys.path
project_root = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(project_root))

from src.agents.hitl import CHAT_MODE_TOOLS
from src.agents.prompt_builder import PromptBuilder
from src.agents.session_log import SessionLog
from src.agents.turn_bootstrap import bootstrap_turn
from src.core import config as citrine_config
from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT, get_session_dir, get_turns_dir
from src.memory.memory_scribe import MemoryScribe
from src.tools.registry import discover_builtin_tools, registry
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS
from src.utils.llm_utils import estimate_tokens


def _extract_turn_1_from_disk(session_dir: Path) -> tuple[str | None, str | None]:
    """Attempt to locate Turn 1's user prompt and timestamp from an existing session on disk."""
    turns_dir = get_turns_dir(session_dir)
    if not turns_dir.exists():
        return None, None

    turn_subdirs = sorted([d for d in turns_dir.iterdir() if d.is_dir()], key=lambda x: x.name)
    if not turn_subdirs:
        return None, None

    first_turn_dir = turn_subdirs[0]
    chat_json = first_turn_dir / "chat_history.json"
    if chat_json.exists():
        try:
            log = SessionLog.from_disk(chat_json)
            for ev in log.events:
                if getattr(ev, "kind", None) == "user":
                    return ev.content, getattr(ev, "timestamp", None)
        except Exception:
            pass

    raw_req = first_turn_dir / "raw_request.txt"
    if raw_req.exists():
        try:
            return raw_req.read_text(encoding="utf-8").strip(), None
        except Exception:
            pass

    return None, None


def _render_ollama_template(model_name: str, messages: list[dict], tools: list[dict], base_url: str) -> str | None:
    """Render the exact Jinja2 chat template of the model if running against Ollama."""
    try:
        import jinja2

        clean_base = base_url.replace("/v1", "").rstrip("/")
        api_url = clean_base + "/api/show"
        req = urllib.request.Request(
            api_url,
            data=json.dumps({"name": model_name}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            template_str = data.get("template")
            if not template_str:
                return None

        env = jinja2.Environment(loader=jinja2.BaseLoader())
        env.filters["tojson"] = lambda x: json.dumps(x, ensure_ascii=False)

        template = env.from_string(template_str)
        return template.render(
            messages=messages,
            tools=tools,
            raise_exception=lambda msg: "",
            namespace=jinja2.runtime.Namespace,
        )
    except Exception:
        return None


async def main():
    parser = argparse.ArgumentParser(
        description="Inspect exactly what Citrine's LLM engine sees on Turn 1 (wire messages, telemetry, literal tool schemas, and token budget)."
    )
    parser.add_argument(
        "--goal",
        "-g",
        type=str,
        default=None,
        help="Turn 1 user prompt (default: loaded from session if existing, or 'Hello Citrine, what can you do?').",
    )
    parser.add_argument(
        "--session",
        "-s",
        type=str,
        default="",
        help="Session ID to inspect or load Turn 1 from (e.g. 20260924_120000).",
    )
    parser.add_argument(
        "--mode",
        "-m",
        type=str,
        default="agent",
        choices=["agent", "chat", "plan"],
        help="Active agent mode: agent, chat, plan (default: agent).",
    )
    parser.add_argument(
        "--tool",
        type=str,
        default="",
        help="Filter tool schemas to inspect a single specific tool (e.g. --tool read_file).",
    )
    parser.add_argument(
        "--tools",
        "-t",
        type=str,
        default="full",
        choices=["full", "summary", "none"],
        help="Tool schemas display level: full (literal JSON schemas model sees, default), summary, or none.",
    )
    parser.add_argument(
        "--templated",
        action="store_true",
        help="Show the raw templated prompt string produced by the model's chat template (Ollama).",
    )
    parser.add_argument(
        "--no-system",
        action="store_true",
        help="Hide the master system prompt content (Message 0).",
    )
    parser.add_argument(
        "--no-user",
        action="store_true",
        help="Hide the Turn 1 user message and telemetry notice (Message 1).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Target model to inspect (default: active model from config).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output the complete wire request as raw JSON (as delivered to LiteLLM).",
    )
    args = parser.parse_args()

    workspace_root = WORKSPACE_ROOT
    install_dir = INSTALL_DIR

    # Discover all built-in tools and workspace skills
    discover_builtin_tools()
    await registry.initialize(workspace_root)

    # Resolve session ID and ephemeral status
    session_id = args.session.strip()
    is_ephemeral = False
    turn_1_content_disk = None
    turn_1_time_disk = None

    if session_id:
        existing_session_dir = get_session_dir(workspace_root, session_id)
        if existing_session_dir.exists():
            turn_1_content_disk, turn_1_time_disk = _extract_turn_1_from_disk(existing_session_dir)
        else:
            is_ephemeral = True
    else:
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        session_id = f"preview_{now_str}"
        is_ephemeral = True

    # Resolve Turn 1 user goal
    if args.goal:
        user_goal = args.goal
    elif turn_1_content_disk:
        user_goal = turn_1_content_disk
    else:
        user_goal = "Hello Citrine, what can you do?"

    timestamp = turn_1_time_disk or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Set up Scribe and Turn 1 SessionLog
    scribe = MemoryScribe(workspace_root, session_id)
    session_log = SessionLog()
    session_log.append("user", user_goal, timestamp, turn=1)

    builder = PromptBuilder()

    model_name = args.model if args.model else citrine_config.get_active_model()
    backend = citrine_config.resolve_backend_for_model(model_name)
    context_window = int(citrine_config.get("llm.context_window", 65535))
    reserve_tokens = int(citrine_config.get("llm.max_output_tokens", 4096))
    payload_token_threshold = int(citrine_config.get("agent.payload_token_threshold", 2000))

    turn_setup = None
    try:
        turn_setup = await bootstrap_turn(
            scribe=scribe,
            tool_registry=registry,
            session_log=session_log,
            prompt_builder=builder,
            user_goal=user_goal,
            workspace_root=workspace_root,
            install_dir=install_dir,
            session_id=session_id,
            active_mode=args.mode,
            model=model_name,
            backend=backend,
            context_window=context_window,
        )

        # Project the exact request messages wire payload
        request_messages = session_log.to_request(
            system_content=turn_setup.system_content,
            context_window=context_window,
            reserve_tokens=reserve_tokens,
            payload_token_threshold=payload_token_threshold,
            session_id=session_id,
        )

        # Resolve tools for active mode
        all_litellm_tools = registry.get_litellm_tools()
        if args.mode == "chat":
            litellm_tools = [
                t for t in all_litellm_tools
                if t.get("function", {}).get("name") in CHAT_MODE_TOOLS
            ]
        else:
            litellm_tools = all_litellm_tools

        # Filter by single tool if requested
        if args.tool:
            litellm_tools = [
                t for t in litellm_tools
                if t.get("function", {}).get("name") == args.tool
            ]

        # Compute accurate token estimates
        tok_system = estimate_tokens(request_messages[0]["content"]) if len(request_messages) > 0 else 0
        tok_user = estimate_tokens(request_messages[1]["content"]) if len(request_messages) > 1 else 0
        tok_tools = estimate_tokens(json.dumps(litellm_tools)) if litellm_tools else 0
        total_prompt_tokens = tok_system + tok_user + tok_tools
        pct_used = (total_prompt_tokens / context_window * 100) if context_window > 0 else 0.0

        temperature = float(citrine_config.get("llm.chat_temperature", 0.2))
        enable_thinking = bool(citrine_config.get("llm.enable_model_thinking", False))
        reasoning_effort = citrine_config.get("llm.reasoning_effort")
        base_url = citrine_config.resolve_backend_base_url(backend)

        # JSON Output Mode
        if args.json:
            wire_payload: dict[str, Any] = {
                "model": model_name,
                "backend": backend,
                "base_url": base_url,
                "temperature": temperature,
                "context_window": context_window,
                "max_output_tokens": reserve_tokens,
                "enable_thinking": enable_thinking,
                "reasoning_effort": reasoning_effort,
                "mode": args.mode,
                "session_id": session_id,
                "messages": request_messages,
                "tools": litellm_tools,
                "token_budget": {
                    "system_prompt_tokens": tok_system,
                    "user_message_tokens": tok_user,
                    "tool_schemas_tokens": tok_tools,
                    "total_turn_1_tokens": total_prompt_tokens,
                    "context_window_limit": context_window,
                    "context_utilization_pct": f"{pct_used:.2f}%",
                },
            }
            print(json.dumps(wire_payload, indent=2, ensure_ascii=False))
            return

        # Human-Readable Display Mode
        print("=" * 80)
        print(f" Citrine Turn 1 Wire Inspector | Workspace: {workspace_root.name}")
        print(f" Session ID: {session_id} | Mode: {args.mode} | Model: {model_name} ({backend})")
        print("=" * 80)

        # Token Budget Telemetry Card
        print("\n┌── Turn 1 Token & Context Budget ──────────────────────────────────────────────┐")
        print(f"│ • Message 0 (System Prompt): {tok_system:>7,d} tokens ({len(request_messages[0]['content']):>7,d} chars)                 │")
        user_char_len = len(request_messages[1]["content"]) if len(request_messages) > 1 else 0
        print(f"│ • Message 1 (User + Telemetry): {tok_user:>5,d} tokens ({user_char_len:>7,d} chars)                 │")
        tools_char_len = len(json.dumps(litellm_tools)) if litellm_tools else 0
        print(f"│ • Tool Schemas ({len(litellm_tools):>2d} tools):     {tok_tools:>5,d} tokens ({tools_char_len:>7,d} chars)                 │")
        print("├──────────────────────────────────────────────────────────────────────────────┤")
        print(f"│ • Total Turn 1 Wire Size:    {total_prompt_tokens:>7,d} tokens / {context_window:<7,d} ({pct_used:>5.1f}% capacity)       │")
        print(f"│ • Max Output Reserve:        {reserve_tokens:>7,d} tokens                                       │")
        thinking_str = f"True ({reasoning_effort})" if enable_thinking and reasoning_effort else str(enable_thinking)
        print(f"│ • Thinking Enabled:          {thinking_str:<12s} | Chat Temperature: {temperature:<4.2f}                   │")
        print("└──────────────────────────────────────────────────────────────────────────────┘")

        # Message 0: System Prompt
        if not args.no_system:
            print("\n" + "═" * 30 + " [MESSAGE 0: ROLE = system] " + "═" * 30)
            if request_messages and request_messages[0].get("role") == "system":
                print(request_messages[0]["content"])
            else:
                print("(No system message in request payload)")
            print("═" * 88)
        else:
            print("\n[MESSAGE 0: ROLE = system hidden via --no-system]")

        # Message 1: User Message with Stamped Telemetry
        if not args.no_user:
            print("\n" + "═" * 28 + " [MESSAGE 1: ROLE = user (TURN 1)] " + "═" * 28)
            if len(request_messages) > 1 and request_messages[1].get("role") == "user":
                print(request_messages[1]["content"])
            else:
                print("(No user message in request payload)")
            print("═" * 88)
        else:
            print("\n[MESSAGE 1: ROLE = user hidden via --no-user]")

        # Tool Schemas: Literal schemas that the model sees
        if args.tools == "full":
            tool_header = f"TOOL SCHEMAS: LITERAL MODEL SCHEMAS ({len(litellm_tools)} Tools)"
            print("\n" + "═" * 20 + f" [{tool_header}] " + "═" * 20)
            print(json.dumps(litellm_tools, indent=2, ensure_ascii=False))
            print("═" * 88)
        elif args.tools == "summary":
            unlocked_count = sum(1 for t in litellm_tools if t.get("function", {}).get("name") in DEFAULT_UNLOCKED_TOOLS)
            locked_count = len(litellm_tools) - unlocked_count
            print("\n" + "═" * 20 + f" TOOL DEFINITIONS SUMMARY ({len(litellm_tools)} Tools | {unlocked_count} Unlocked, {locked_count} Locked by Skill) " + "═" * 20)
            for tool in litellm_tools:
                fn = tool.get("function", {})
                name = fn.get("name", "unknown")
                desc = fn.get("description", "").split("\n")[0]
                if len(desc) > 58:
                    desc = desc[:55] + "..."

                if args.mode == "chat":
                    badge = "[CHAT MODE] "
                elif name in DEFAULT_UNLOCKED_TOOLS:
                    badge = "[UNLOCKED]  "
                else:
                    badge = "[LOCKED]    "
                print(f" {badge} {name:<26s} {desc}")
            print("═" * 88)

        # Raw Templated Prompt String (Tokenizer input)
        if args.templated:
            print("\n" + "═" * 20 + " [RENDERED MODEL TEMPLATE (RAW STRING MODEL RECEIVES)] " + "═" * 20)
            rendered = _render_ollama_template(model_name, request_messages, litellm_tools, base_url)
            if rendered:
                print(rendered)
            else:
                print(f"(Could not fetch or render template for '{model_name}' from {base_url})")
            print("═" * 88)

    finally:
        # Clean up ephemeral session directory created during preview
        if is_ephemeral:
            try:
                preview_session_dir = get_session_dir(workspace_root, session_id)
                if preview_session_dir.exists():
                    shutil.rmtree(preview_session_dir, ignore_errors=True)
            except Exception:
                pass


if __name__ == "__main__":
    asyncio.run(main())
