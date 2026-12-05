"""The interface every LLM provider implements."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, ClassVar


class LLMResponseError(RuntimeError):
    """The model returned no usable structured result (refusal, truncation, bad JSON)."""


class LLMClient(ABC):
    provider: ClassVar[str]
    model: str

    @abstractmethod
    def complete_json(
        self, system: str, prompt: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return the model's answer as a JSON object matching ``schema``, plus call
        statistics (token counts, stop reason, ...) for logging."""

    @staticmethod
    def parse_json_object(text: str) -> dict[str, Any]:
        if not text.strip():
            raise LLMResponseError("Response contained no structured result")
        try:
            result = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMResponseError("Structured result was not valid JSON") from exc
        if not isinstance(result, dict):
            raise LLMResponseError("Structured result was not a JSON object")
        return result


class StreamLogger:
    """Logs a model's streamed output as it arrives, one line (or ``max_chars`` chunk) at a
    time, so a long generation shows progress instead of silence until the call finishes.

    ``kind`` separates the model's reasoning (``thinking``) from its answer (``answer``).
    """

    def __init__(self, logger: logging.Logger, max_chars: int = 200) -> None:
        self._logger = logger
        self._max_chars = max_chars
        self._buffers: dict[str, str] = {}

    def feed(self, kind: str, text: str) -> None:
        if not text:
            return
        buffer = self._buffers.get(kind, "") + text
        while True:
            line, newline, rest = buffer.partition("\n")
            if newline:
                self._emit(kind, line)
                buffer = rest
            elif len(buffer) >= self._max_chars:
                self._emit(kind, buffer[: self._max_chars])
                buffer = buffer[self._max_chars :]
            else:
                break
        self._buffers[kind] = buffer

    def flush(self) -> None:
        for kind, buffer in self._buffers.items():
            self._emit(kind, buffer)
        self._buffers.clear()

    def _emit(self, kind: str, text: str) -> None:
        if text.strip():
            self._logger.info("LLM stream", extra={"stream": kind, "text": text})
