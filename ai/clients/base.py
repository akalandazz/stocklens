"""The interface every LLM provider implements."""

from __future__ import annotations

import json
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
