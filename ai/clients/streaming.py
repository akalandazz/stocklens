"""Logging for streamed LLM output, shared by the providers."""

from __future__ import annotations

import logging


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
