from __future__ import annotations

import json
import logging
from typing import Any, ClassVar

import httpx

from ai.clients.streaming import StreamLogger
from research.interfaces import LLMClient, LLMResponseError

logger = logging.getLogger(__name__)


class OllamaClient(LLMClient):
    """A local Ollama model, using Ollama's JSON-schema structured output."""

    provider: ClassVar[str] = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        num_ctx: int = 32_768,
        think: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        # Ollama's default context window is small and it silently drops the start of a
        # prompt that does not fit, so the evidence JSON needs an explicit, larger window.
        self._num_ctx = num_ctx
        self._think = think
        self._transport = transport

    def complete_json(
        self, system: str, prompt: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": schema,
            "stream": True,
            "think": self._think,
            "options": {"num_ctx": self._num_ctx, "temperature": 0},
        }
        # Streamed so the output is logged as it is generated. The timeout then applies
        # between chunks, so a long answer is not cut off while tokens keep arriving.
        with (
            httpx.Client(
                base_url=self._base_url, timeout=self._timeout, transport=self._transport
            ) as client,
            client.stream("POST", "/api/chat", json=payload) as response,
        ):
            if response.status_code == 404:
                raise LLMResponseError(
                    f"Ollama model '{self.model}' is not available; "
                    f"run `ollama pull {self.model}` or set OLLAMA_MODEL"
                )
            if response.is_error:
                response.read()
            response.raise_for_status()
            content, data = _read_stream(response)
        used = (data.get("prompt_eval_count") or 0) + (data.get("eval_count") or 0)
        if data.get("done_reason") == "length" or used >= self._num_ctx:
            raise LLMResponseError(
                f"Ollama context window ({self._num_ctx} tokens) was exhausted, so the prompt "
                "or the answer was cut off; raise OLLAMA_NUM_CTX"
            )
        return self.parse_json_object(content), _generation_stats(data, self._num_ctx)


def _read_stream(response: httpx.Response) -> tuple[str, dict[str, Any]]:
    """Log each streamed chunk and return the full answer text plus the final chunk,
    which carries the token counts and timings."""
    stream_log = StreamLogger(logger)
    parts: list[str] = []
    final: dict[str, Any] = {}
    try:
        for line in response.iter_lines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise LLMResponseError(f"Ollama stopped with an error: {chunk['error']}")
            message = chunk.get("message") or {}
            stream_log.feed("thinking", message.get("thinking") or "")
            text = message.get("content") or ""
            stream_log.feed("answer", text)
            parts.append(text)
            if chunk.get("done"):
                final = chunk
    finally:
        stream_log.flush()
    if not final:
        raise LLMResponseError("Ollama stream ended before the response was complete")
    return "".join(parts), final


def _generation_stats(data: dict[str, Any], num_ctx: int) -> dict[str, Any]:
    """Token counts and timings from an Ollama response (durations are in nanoseconds)."""
    output_tokens = data.get("eval_count") or 0
    eval_seconds = (data.get("eval_duration") or 0) / 1e9
    return {
        "input_tokens": data.get("prompt_eval_count"),
        "output_tokens": output_tokens,
        "num_ctx": num_ctx,
        "load_s": round((data.get("load_duration") or 0) / 1e9, 1),
        "tokens_per_s": round(output_tokens / eval_seconds, 1) if eval_seconds else None,
        "stop_reason": data.get("done_reason"),
    }
