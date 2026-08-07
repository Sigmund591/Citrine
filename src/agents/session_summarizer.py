# Citrine v0.2.0
# src/agents/session_summarizer.py
# Purpose: Exit-time session summarization via LLM.
#
# Owns:
#   - The fallback chain: chronology → v1 adapter → raw text.
#   - History truncation before sending to the model.
#   - KernelRequest construction with hardcoded summary parameters.
#   - Empty-response fallback (raw chronology instead of 0-byte file).
#
# Does NOT own:
#   - Writing the summary file to disk (caller's responsibility).
#   - UI updates or exit lifecycle (main.py: _summarize_and_exit).
#   - Session directory paths (MemoryScribe).

from typing import TYPE_CHECKING

from src.core.schemas import KernelRequest

if TYPE_CHECKING:
    from src.kernel.kernel_adapter import KernelAdapter
    from src.memory.memory_scribe import MemoryScribe
    from src.agents.session_log import SessionLog


async def summarize_session(
    kernel: "KernelAdapter",
    scribe: "MemoryScribe",
    session_log: "SessionLog",
    model: str,
    max_chars: int = 60000,
) -> str:
    """Generate a session summary. Returns the summary text.

    Fallback chain: `scribe.get_session_chronology()` → raw session_log
    formatting (if chronology is empty/missing) → LLM summarization → raw
    chronology fallback (if the model returns an empty response), so exit
    never produces a 0-byte summary file.
    """
    history_text = scribe.get_session_chronology()
    if not history_text or history_text == "No turns recorded.":
        if session_log.events:
            history_text = scribe.format_events(session_log.events)
        else:
            history_text = "No history available."

    # Safeguard: truncate characters if history is excessively large
    if len(history_text) > max_chars:
        history_text = "... (earlier turns omitted) ...\n" + history_text[-max_chars:]

    prompt = "Summarize the key events, goals, and findings from this session into a concise session summary. Output ONLY the markdown text for the summary."

    request = KernelRequest(
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": history_text},
        ],
        model=model,
        max_output_tokens=2000,
        context_window=16384,
        temperature=0.3,
    )

    response = await kernel.generate(request)
    summary_text = response.text.strip() if response and response.text else ""

    # Fallback: if generation returns empty or fails, write raw chronology to prevent 0-byte file
    if not summary_text:
        summary_text = (
            "# Session Summary\n\n"
            "(Warning: Summary generation returned an empty response. Falling back to the raw chronology below.)\n\n"
            f"{history_text}"
        )

    return summary_text
