# tests/kernel/test_terminal_contract.py
# Purpose: Regression tests for the turn-terminal contract. Live sessions
#          (2026-07-12) showed that removing the final_answer instruction let
#          thinking models finish turns entirely inside <think> — the tool
#          call is the format attractor that pulls small models out of the
#          think channel. These tests pin (a) the prompts instructing
#          final_answer as the terminal, and (b) the kernel's ability to hard-
#          disable the think channel on forced-finalization requests.

from pathlib import Path

from src.kernel.prompt_builder import PromptBuilder
from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest


# ── Prompts instruct final_answer as the terminal ─────────────────────────────

def test_agent_mode_prompt_requires_final_answer(tmp_path: Path):
    prompt = PromptBuilder().build_master_index_prompt(
        tmp_path, tmp_path, session_id="s1", active_mode="agent"
    )
    assert "final_answer" in prompt
    assert "<think>" in prompt  # the never-leave-answer-in-think warning


def test_chat_mode_prompt_requires_final_answer(tmp_path: Path):
    prompt = PromptBuilder().build_master_index_prompt(
        tmp_path, tmp_path, session_id="s1", active_mode="chat"
    )
    assert "final_answer" in prompt


# ── Kernel can hard-disable the think channel ─────────────────────────────────

def _req(enable_thinking: bool) -> KernelRequest:
    return KernelRequest(
        messages=[{"role": "user", "content": "hi"}],
        model="test-model",
        max_output_tokens=64,
        context_window=4096,
        temperature=0.5,
        enable_thinking=enable_thinking,
    )


def test_think_true_when_request_enables_it():
    k = KernelAdapter()
    k.backend = "ollama"
    kwargs, _ = k._prepare_litellm_kwargs(_req(True))
    assert kwargs.get("think") is True


def test_think_false_sent_on_forced_finalization_for_thinking_models():
    """When the model is thinking-capable but the request disables thinking
    (forced finalization / stranded recovery), think=False must be sent so the
    answer physically cannot be buried in a <think> block."""
    k = KernelAdapter()
    k.backend = "ollama"
    k.config = {**k.config, "enable_model_thinking": True}
    kwargs, _ = k._prepare_litellm_kwargs(_req(False))
    assert kwargs.get("think") is False


def test_think_omitted_entirely_for_non_thinking_models():
    """Non-thinking models reject the think parameter — it must be absent."""
    k = KernelAdapter()
    k.backend = "ollama"
    k.config = {**k.config, "enable_model_thinking": False}
    kwargs, _ = k._prepare_litellm_kwargs(_req(False))
    assert "think" not in kwargs
