from __future__ import annotations

import json
import logging
from typing import Any, ClassVar

import httpx

from ai.clients.streaming import StreamLogger
from research.interfaces import LLMClient, LLMResponseError

logger = logging.getLogger(__name__)

# The API's default output cap is 8K tokens without thinking and 64K with it; reasoning
# counts toward the cap, so set it explicitly with room for both.
MAX_TOKENS = 65_536

# DeepSeek's JSON mode guarantees a JSON object but not its shape (no json_schema format),
# so the schema goes into the system prompt. The validation steps still check the result.
SCHEMA_INSTRUCTION = (
    "\n\nRespond with a single JSON object, and nothing else, that matches this JSON "
    "schema:\n{schema}"
)

# Statuses that would fail again unchanged, with the setting or action that fixes them.
_STATUS_HINTS = {
    400: "invalid request",
    401: "authentication failed; check DEEPSEEK_API_KEY",
    402: "insufficient account balance",
    404: "endpoint or model not found; check DEEPSEEK_BASE_URL and DEEPSEEK_MODEL",
    422: "invalid parameters; check DEEPSEEK_MODEL",
}

# finish_reason values that mean the answer is not a complete result.
_INCOMPLETE = {
    "length": f"Response hit max_tokens ({MAX_TOKENS}) before the JSON was complete",
    "content_filter": "Model declined the request (content filter)",
    "insufficient_system_resource": "DeepSeek stopped early: insufficient system resources",
    "aborted": "DeepSeek aborted the response",
}


class DeepSeekClient(LLMClient):
    """DeepSeek's hosted models over its OpenAI-format chat completions API."""

    provider: ClassVar[str] = "deepseek"

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        timeout_seconds: float,
        base_url: str = "https://api.deepseek.com",
        thinking: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._thinking = thinking
        self._transport = transport

    def complete_json(
        self, system: str, prompt: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": system + SCHEMA_INSTRUCTION.format(schema=json.dumps(schema)),
                },
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": MAX_TOKENS,
            "thinking": {"type": "enabled" if self._thinking else "disabled"},
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if not self._thinking:
            # Temperature has no effect in thinking mode.
            payload["temperature"] = 0
        # Streamed so the output is logged as it is generated. The timeout then applies
        # between chunks, so a long answer is not cut off while tokens keep arriving.
        with (
            httpx.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
                headers={"Authorization": f"Bearer {self._api_key}"},
            ) as client,
            client.stream("POST", "/chat/completions", json=payload) as response,
        ):
            if response.is_error:
                response.read()
                hint = _STATUS_HINTS.get(response.status_code)
                if hint:
                    raise LLMResponseError(
                        f"DeepSeek returned {response.status_code} ({hint}): "
                        f"{_error_message(response)}"
                    )
            response.raise_for_status()
            content, final = _read_stream(response)
        finish_reason = final.get("finish_reason")
        if finish_reason in _INCOMPLETE:
            raise LLMResponseError(_INCOMPLETE[finish_reason])
        return self.parse_json_object(content), _generation_stats(final)


def _read_stream(response: httpx.Response) -> tuple[str, dict[str, Any]]:
    """Log each streamed chunk and return the answer text plus the final state
    (finish reason, usage and the model that served the request)."""
    stream_log = StreamLogger(logger)
    parts: list[str] = []
    final: dict[str, Any] = {}
    done = False
    try:
        for line in response.iter_lines():
            # Blank lines separate events; lines starting with ":" are SSE comments.
            if not line.startswith("data:"):
                continue
            data = line[len("data:") :].strip()
            if data == "[DONE]":
                done = True
                break
            chunk = json.loads(data)
            if "error" in chunk:
                raise LLMResponseError(f"DeepSeek stopped with an error: {chunk['error']}")
            final["model"] = chunk.get("model") or final.get("model")
            if chunk.get("usage"):
                final["usage"] = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                stream_log.feed("thinking", delta.get("reasoning_content") or "")
                text = delta.get("content") or ""
                stream_log.feed("answer", text)
                parts.append(text)
                if choice.get("finish_reason"):
                    final["finish_reason"] = choice["finish_reason"]
    finally:
        stream_log.flush()
    if not done or "finish_reason" not in final:
        raise LLMResponseError("DeepSeek stream ended before the response was complete")
    return "".join(parts), final


def _error_message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error") or {}
    except (ValueError, AttributeError):
        return response.text[:500]
    if isinstance(error, dict):
        return str(error.get("message") or error)
    return str(error)


def _generation_stats(final: dict[str, Any]) -> dict[str, Any]:
    usage = final.get("usage") or {}
    return {
        "served_by": final.get("model"),
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "cache_hit_tokens": usage.get("prompt_cache_hit_tokens"),
        "stop_reason": final.get("finish_reason"),
    }
