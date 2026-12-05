from typing import Any, ClassVar

import pytest

from research.analyst import PORTFOLIO_SCHEMA, SYSTEM_PROMPT, LLMAnalyst
from research.interfaces import LLMClient
from research.models import CompanyResult


class FakeClient(LLMClient):
    provider: ClassVar[str] = "fake"

    def __init__(self, answer: dict[str, Any]) -> None:
        self.model = "fake-model"
        self.answer = answer
        self.calls: list[tuple[str, str, dict]] = []

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any]):
        self.calls.append((system, prompt, schema))
        return self.answer, {}


def test_synthesize_sends_portfolio_schema_and_returns_model_claims() -> None:
    client = FakeClient(
        {
            "comparative_assessment": [{"text": "Qualitative.", "source_ids": ["facts"]}],
            "caveats": ["Thin evidence"],
        }
    )
    results = [CompanyResult(ticker="FAIL", status="failed", error="boom")]

    report = LLMAnalyst(client, investment_horizon="2-4").synthesize(results)

    ((system, prompt, schema),) = client.calls
    assert system == SYSTEM_PROMPT
    assert schema == PORTFOLIO_SCHEMA
    assert "2-4 years" in prompt
    assert "Unavailable analyses: ['FAIL']" in prompt
    assert report.comparative_assessment[0].source_ids == ["facts"]
    assert report.caveats == ["Thin evidence"]


def test_analyst_needs_an_investment_horizon() -> None:
    with pytest.raises(ValueError, match="investment_horizon"):
        LLMAnalyst(FakeClient({}), investment_horizon="")
