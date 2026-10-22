#!/usr/bin/env python3
# Citrine
# scripts/speak_turn_summary.py
# Purpose: Antigravity lifecycle hook and CLI utility to speak turn summaries via Citrine Kokoro TTS.
#          Supports background streaming playback, interruption on new turns, and summary extraction.

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PID_FILE = Path("/tmp/citrine_antigravity_tts.pid")
TEXT_FILE = Path("/tmp/citrine_antigravity_tts.txt")
MAX_SUMMARY_CHARS = 1200


def stop_existing_player() -> None:
    """Terminate any currently running background TTS playback process."""
    if not PID_FILE.exists():
        return
    try:
        pid_str = PID_FILE.read_text(encoding="utf-8").strip()
        if pid_str.isdigit():
            pid = int(pid_str)
            os.kill(pid, signal.SIGTERM)
            # Short grace period for cleanup
            for _ in range(5):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.05)
                except OSError:
                    break
    except (OSError, ValueError):
        pass
    finally:
        try:
            if PID_FILE.exists():
                PID_FILE.unlink()
        except OSError:
            pass


def prepare_speech_text(
    content: str,
    max_chars: int | None = None,
    brief: bool = False,
) -> str:
    """Prepare speech-friendly text from an agent response.

    Args:
        content: Raw markdown text from the agent response.
        max_chars: Optional character limit for speech synthesis.
        brief: If True, attempts to extract only a designated 'Summary' or 'Changes'
            section instead of the full response.

    Returns:
        Cleaned text ready for Kokoro TTS synthesis.
    """
    if not content or not content.strip():
        return ""

    lines = content.strip().splitlines()

    # If brief mode is requested, look for dedicated summary sections
    if brief:
        summary_lines: list[str] = []
        in_summary_section = False
        for line in lines:
            stripped = line.strip()
            lower = stripped.lower()
            if lower.startswith(("#", "###", "##", "**")) and any(
                kw in lower for kw in ("summary", "changes", "what was done", "what changed", "overview")
            ):
                in_summary_section = True
                summary_lines.append(stripped)
                continue
            elif in_summary_section and lower.startswith(("#", "###", "##")) and not any(
                kw in lower for kw in ("summary", "changes", "what was done", "what changed", "overview")
            ):
                break

            if in_summary_section:
                summary_lines.append(line)

        if summary_lines:
            candidate = "\n".join(summary_lines).strip()
            if len(candidate) > 50:
                if max_chars and len(candidate) > max_chars:
                    candidate = candidate[:max_chars].rsplit(" ", 1)[0] + "."
                return candidate

    # Standard / full mode: retain all sections and text, replacing code blocks with spoken cues
    filtered_lines: list[str] = []
    in_code_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            if in_code_fence:
                filtered_lines.append("Code snippet provided.")
            continue
        if not in_code_fence:
            # Skip horizontal separator rules
            if stripped in ("---", "___", "***"):
                continue
            filtered_lines.append(line)

    text = "\n".join(filtered_lines).strip()
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + ".\nResponse truncated."
    return text


def extract_summary_text(content: str, max_chars: int = MAX_SUMMARY_CHARS) -> str:
    """Backward-compatible helper for extracting brief summary text."""
    return prepare_speech_text(content, max_chars=max_chars, brief=True)


def find_last_response_from_transcript(transcript_path: str) -> str | None:
    """Parse transcript.jsonl backward to locate the final PLANNER_RESPONSE."""
    path = Path(transcript_path)
    if not path.is_file():
        return None

    last_response = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    entry = json.loads(line_str)
                except Exception:
                    continue

                if (
                    entry.get("source") == "MODEL"
                    and entry.get("type") == "PLANNER_RESPONSE"
                    and entry.get("status") == "DONE"
                ):
                    content = entry.get("content", "")
                    tool_calls = entry.get("tool_calls")
                    if content and not tool_calls:
                        last_response = content
    except Exception:
        return None

    return last_response


def play_audio_worker(text_file: Path) -> None:
    """Worker process that streams audio playback via Kokoro TTS."""
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")

    from src.audio.tts_engine import tts

    def handle_signal(_signum: int, _frame: Any) -> None:
        try:
            tts.interrupt()
            tts.shutdown()
        except Exception:
            pass
        if PID_FILE.exists():
            try:
                PID_FILE.unlink()
            except OSError:
                pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    try:
        if not text_file.is_file():
            return
        text = text_file.read_text(encoding="utf-8").strip()
        if not text or not tts.enabled:
            return

        # Queue all paragraphs into KokoroTTS's parallel worker + player threads
        tts.speak(text)

        # Wait until text queue is drained, synthesis is idle, and audio queue is empty
        while not tts.text_queue.empty() or not tts.audio_queue.empty() or tts._inference_lock.locked():
            time.sleep(0.05)

        # Wait for the final audio chunk to finish playing on sounddevice
        import sounddevice as sd

        while True:
            try:
                stream = sd.get_stream()
                if stream is None or not getattr(stream, "active", False):
                    break
            except RuntimeError:
                break
            time.sleep(0.05)
    except Exception as e:
        sys.stderr.write(f"TTS playback error: {e}\n")
    finally:
        try:
            if PID_FILE.exists():
                PID_FILE.unlink()
            if text_file.exists():
                text_file.unlink()
        except OSError:
            pass


def handle_stop_event(data: dict) -> None:
    """Handle Antigravity 'Stop' hook event."""
    # Check if disabled via environment variable
    if os.getenv("CITRINE_TTS_HOOK", "1").lower() in ("0", "false", "no"):
        print(json.dumps({}))
        return

    # Check termination reason
    term_reason = data.get("terminationReason", "model_stop")
    if term_reason not in ("model_stop", ""):
        print(json.dumps({}))
        return

    stop_existing_player()

    transcript_path = data.get("transcriptPath")
    if not transcript_path:
        print(json.dumps({}))
        return

    raw_content = find_last_response_from_transcript(transcript_path)
    if not raw_content:
        print(json.dumps({}))
        return

    speech_text = prepare_speech_text(raw_content, max_chars=8000, brief=False)
    if not speech_text.strip():
        print(json.dumps({}))
        return

    # Write summary text to temporary file
    TEXT_FILE.write_text(speech_text, encoding="utf-8")

    # Spawn playback in detached background process so hook returns immediately
    import subprocess

    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--play",
        "--text-file",
        str(TEXT_FILE),
    ]
    subprocess.Popen(
        cmd,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(PROJECT_ROOT),
    )

    # Hooks must return a JSON response on stdout
    print(json.dumps({}))


def find_latest_transcript() -> Path | None:
    """Find the most recently modified Antigravity transcript file."""
    search_dirs = [
        Path.home() / ".gemini" / "antigravity-ide" / "brain",
        Path.home() / ".gemini" / "antigravity" / "brain",
        Path.home() / ".gemini" / "antigravity-cli" / "brain",
    ]
    all_transcripts: list[Path] = []
    for base in search_dirs:
        if base.is_dir():
            all_transcripts.extend(base.glob("*/.system_generated/logs/transcript.jsonl"))
    if not all_transcripts:
        return None
    return max(all_transcripts, key=lambda p: p.stat().st_mtime)


def handle_pre_invocation_event(_data: dict) -> None:
    """Handle Antigravity 'PreInvocation' hook event: mute speech on new turn."""
    stop_existing_player()
    print(json.dumps({"injectSteps": []}))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Citrine Antigravity Voice Assistant — Speaks agent turn summaries via Kokoro TTS",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  uv run python scripts/speak_turn_summary.py --last
  uv run python scripts/speak_turn_summary.py --last --brief
  uv run python scripts/speak_turn_summary.py "Refactor complete."
  uv run python scripts/speak_turn_summary.py --silence
        """,
    )
    parser.add_argument(
        "--last",
        action="store_true",
        help="Speak the last response from the active Antigravity conversation",
    )
    parser.add_argument(
        "--brief",
        action="store_true",
        help="Extract only a brief summary section instead of the full response",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="Optional maximum character count to synthesize",
    )
    parser.add_argument(
        "--event",
        choices=["stop", "pre-invocation"],
        help="Antigravity hook event type (internal hook protocol)",
    )
    parser.add_argument(
        "--play",
        action="store_true",
        help="Run playback worker directly",
    )
    parser.add_argument(
        "--text-file",
        type=Path,
        help="Path to text file for playback",
    )
    parser.add_argument(
        "--silence",
        "--stop",
        dest="silence",
        action="store_true",
        help="Stop any ongoing speech playback",
    )
    parser.add_argument(
        "text",
        nargs="?",
        help="Text string to speak immediately",
    )

    args = parser.parse_args()

    if args.silence:
        stop_existing_player()
        print("TTS playback silenced.")
        return

    if args.last:
        stop_existing_player()
        latest = find_latest_transcript()
        if not latest:
            print("No Antigravity transcript found.")
            return
        print(f"Reading transcript: {latest}")
        raw_content = find_last_response_from_transcript(str(latest))
        if not raw_content:
            print("No agent response found in transcript.")
            return
        speech_text = prepare_speech_text(raw_content, max_chars=args.max_chars, brief=args.brief)
        label = "Brief Summary" if args.brief else "Full Response"
        print(f"\n[{label} Extracted ({len(speech_text)} chars)]:\n{speech_text}\n")
        print("Speaking via Citrine Kokoro TTS (Ctrl+C to stop)...")
        TEXT_FILE.write_text(speech_text, encoding="utf-8")
        play_audio_worker(TEXT_FILE)
        return

    if args.play:
        if args.text_file:
            play_audio_worker(args.text_file)
        elif args.text:
            TEXT_FILE.write_text(args.text, encoding="utf-8")
            play_audio_worker(TEXT_FILE)
        else:
            print("Error: --play requires text or --text-file. To speak the last response, use --last.")
        return

    if args.event == "stop":
        try:
            raw = sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
        except Exception:
            payload = {}
        handle_stop_event(payload)
        return

    if args.event == "pre-invocation":
        try:
            raw = sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
        except Exception:
            payload = {}
        handle_pre_invocation_event(payload)
        return

    # Direct CLI usage: speak provided text or show usage
    if args.text:
        stop_existing_player()
        print(f"Speaking: '{args.text}' via Citrine Kokoro TTS...")
        TEXT_FILE.write_text(args.text, encoding="utf-8")
        play_audio_worker(TEXT_FILE)
        return

    parser.print_help()


if __name__ == "__main__":
    main()
