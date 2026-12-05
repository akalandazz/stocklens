from __future__ import annotations

import logging
from typing import Any, ClassVar

from anthropic import Anthropic

from ai.clients.streaming import StreamLogger
from research.interfaces import LLMClient, LLMResponseError

logger = logging.getLogger(__name__)

# Thinking is always on for Claude Opus 5.5 and counts toward max_tokens, so leave room
# for it as well as the JSON answer. The request is streamed, so a large cap does not
# risk an HTTP timeout.
MAX_TOKENS = 64_000
EFFORT = "high"
# On a safety-classifier refusal, the API re-runs the request on Anthropic's recommended
# fallback model for that refusal category, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SDK_MAX_RETRIES = 3


class AnthropicClient(LLMClient):
    provider: ClassVar[str] = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        timeout_seconds: float,
        client: Anthropic | None = None,
    ) -> None:
        self.model = model
        # The SDK retries connection errors, timeouts, 429s and 5xx responses with
        # backoff. It does not retry 400/401/403/404, which would fail again.
        self._client = client or Anthropic(
            api_key=api_key, timeout=timeout_seconds, max_retries=SDK_MAX_RETRIES
        )

    def complete_json(
        self, system: str, prompt: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        # Streamed so the output is logged as it is generated. Thinking stays at its
        # default display ("omitted") on Claude Opus 5.5, so only the answer has text.
        stream_log = StreamLogger(logger)
        try:
            with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={
                    "effort": EFFORT,
                    "format": {"type": "json_schema", "schema": schema},
                },
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                for event in stream:
                    if event.type != "content_block_delta":
                        continue
                    if event.delta.type == "text_delta":
                        stream_log.feed("answer", event.delta.text)
                    elif event.delta.type == "thinking_delta":
                        stream_log.feed("thinking", event.delta.thinking)
                response = stream.get_final_message()
        finally:
            stream_log.flush()
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None)
            raise LLMResponseError(f"Model declined the request (category: {category})")
        if response.stop_reason == "max_tokens":
            raise LLMResponseError(
                f"Response hit max_tokens ({MAX_TOKENS}) before the JSON was complete"
            )
        text = "".join(block.text for block in response.content if block.type == "text")
        stats = {
            # Differs from the requested model when a refusal fallback served the request.
            "served_by": response.model,
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "stop_reason": response.stop_reason,
        }
        return self.parse_json_object(text), stats
