# Citrine v0.1.5
# src/agents/middleware.py
# Version: 1
import copy
import json
import litellm
from typing import Any

class PromptMiddleware:
    def __init__(self, synthesizer_model: str, payload_token_threshold: int):
        self.synthesizer_model = synthesizer_model
        self.payload_token_threshold = payload_token_threshold

    def format_request(self, chat_history: list[dict[str, Any]], system_content: str) -> list[dict]:
        request_messages: list[dict] = []
        for msg in chat_history:
            content = msg["content"]

            # SPITEFUL PATCH: The prompt 'identity.md' has ALWAYS literally told the model to 
            # "read the [Metadata: Time=... | Turn=X] prefix", but the original genius who
            # wrote this pipeline forgot to actually inject it, leaving the model blind and confused.
            # We explicitly inject it here so the system prompt actually works.
            if msg["role"] == "user" or msg["role"] == "tool":
                turn = msg.get("turn", "?")
                timestamp = msg.get("timestamp", "?")
                if turn != "?" and timestamp != "?":
                    prefix = f"[Metadata: Time={timestamp} | Turn={turn}]\n"
                    if not content.startswith("[Metadata: Time="):
                        content = f"{prefix}{content}"

            # CRITICAL: Strip whitespace from previous assistant messages to prevent
            # models like Gemma 4 from emitting early stop tokens when tool_calls are present.
            if msg["role"] == "assistant":
                content = content.strip()

            # Auto-Framing (Prompt Middleware) for large user payloads
            if msg["role"] == "user":
                if "_tokens" not in msg:
                    try:
                        msg["_tokens"] = litellm.token_counter(
                            model=self.synthesizer_model, text=content
                        )
                    except Exception:
                        msg["_tokens"] = (len(content) // 3) + 50
                
                if msg["_tokens"] > self.payload_token_threshold:
                    if "<context_document" not in content:
                        import uuid
                        boundary_id = uuid.uuid4().hex[:6]
                        content = f"<context_document_{boundary_id}>\n{content}\n</context_document_{boundary_id}>\n\n<system_notice>\nThe user has provided a large data payload above. Please analyze the document and fulfill any instructions provided within the text.\n</system_notice>"
                        msg["_tokens"] += 50 # Roughly account for the wrapper tokens

            new_msg = {"role": msg["role"], "content": content}

            if "name" in msg:
                new_msg["name"] = msg["name"]
            if "tool_calls" in msg:
                # Sanitize arguments to prevent LiteLLM JSONDecodeError crashes
                sanitized_tool_calls = []
                for tc in msg["tool_calls"]:
                    tc_copy = copy.deepcopy(tc)
                    try:
                        args_str = tc_copy.get("function", {}).get("arguments", "{}")
                        if not isinstance(args_str, str):
                            args_str = json.dumps(args_str)
                        json.loads(args_str)
                    except json.JSONDecodeError:
                        if "function" in tc_copy:
                            tc_copy["function"]["arguments"] = "{}"
                    sanitized_tool_calls.append(tc_copy)
                new_msg["tool_calls"] = sanitized_tool_calls
            if "tool_call_id" in msg:
                new_msg["tool_call_id"] = msg["tool_call_id"]

            if "_tokens" not in msg:
                try:
                    # Accurately count tokens using the model's actual tokenizer
                    msg["_tokens"] = litellm.token_counter(
                        model=self.synthesizer_model, text=content
                    )
                except Exception:
                    msg["_tokens"] = (len(content) // 3) + 50

            new_msg["_tokens"] = msg["_tokens"]
            request_messages.append(new_msg)

        if system_content:
            request_messages.insert(0, {"role": "system", "content": system_content})

        return request_messages
