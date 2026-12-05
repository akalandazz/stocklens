import json
import logging

import httpx
import pytest
from anthropic import Anthropic, BadRequestError

from ai.clients.anthropic import FALLBACK_BETA, MAX_TOKENS, AnthropicClient
from research.analyst import CLAIM_SECTIONS, CLAIMS_SCHEMA, PORTFOLIO_SCHEMA, LLMAnalyst
from research.interfaces import LLMResponseError
from research.models import CompanySnapshot, ResearchBundle, SourceReference

VALID_ANALYSIS = {
    section: [{"text": "Qualitative claim.", "source_ids": ["facts"]}] for section in CLAIM_SECTIONS
}


def _message(text: str | None, stop_reason: str = "end_turn", **extra) -> dict:
    content = [] if text is None else [{"type": "text", "text": text}]
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
        **extra,
    }


def _sse(message: dict, piece_size: int = 40) -> bytes:
    """``message`` as the server-sent events of a streamed response: each text block
    arrives in ``piece_size`` deltas, and the stop reason in the closing message_delta."""
    events: list[tuple[str, dict]] = [
        (
            "message_start",
            {
                "message": {
                    **message,
                    "content": [],
                    "stop_reason": None,
                    "stop_details": None,
                    "usage": {"input_tokens": message["usage"]["input_tokens"], "output_tokens": 0},
                }
            },
        )
    ]
    for index, block in enumerate(message["content"]):
        events.append(
            ("content_block_start", {"index": index, "content_block": {"type": "text", "text": ""}})
        )
        text = block["text"]
        for start in range(0, len(text), piece_size):
            delta = {"type": "text_delta", "text": text[start : start + piece_size]}
            events.append(("content_block_delta", {"index": index, "delta": delta}))
        events.append(("content_block_stop", {"index": index}))
    delta = {
        "stop_reason": message["stop_reason"],
        "stop_sequence": None,
        "stop_details": message.get("stop_details"),
    }
    events.append(
        (
            "message_delta",
            {"delta": delta, "usage": {"output_tokens": message["usage"]["output_tokens"]}},
        )
    )
    events.append(("message_stop", {}))
    return "".join(
        f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n" for name, data in events
    ).encode()


class Recorder:
    def __init__(self, status: int, body: dict) -> None:
        self.status = status
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json=self.body)
        return httpx.Response(
            200, content=_sse(self.body), headers={"content-type": "text/event-stream"}
        )


def _adapter(recorder: Recorder, max_retries: int = 0) -> LLMAnalyst:
    sdk = Anthropic(
        api_key="test-key",
        max_retries=max_retries,
        http_client=httpx.Client(transport=httpx.MockTransport(recorder)),
    )
    client = AnthropicClient(
        api_key="test-key", model="claude-opus-5-5", timeout_seconds=600, client=sdk
    )
    return LLMAnalyst(client, investment_horizon="2-4")


def _bundle() -> ResearchBundle:
    return ResearchBundle(
        snapshot=CompanySnapshot(
            ticker="TEST",
            company_name="Test Robotics",
            sources=[
                SourceReference(
                    id="facts",
                    url="https://example.com",
                    title="Company facts",
                    source_type="financial_data",
                )
            ],
        )
    )


def test_request_uses_structured_outputs_and_fallbacks_without_forced_tools() -> None:
    recorder = Recorder(200, _message(json.dumps(VALID_ANALYSIS)))

    analysis = _adapter(recorder).analyze(_bundle())

    (request,) = recorder.requests
    body = json.loads(request.content)
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == MAX_TOKENS
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": CLAIMS_SCHEMA}
    assert body["output_config"]["effort"] == "high"
    assert body["fallbacks"] == "default"
    assert body["stream"] is True
    assert FALLBACK_BETA in request.headers["anthropic-beta"]
    # Claude Opus 5.5 rejects forced tool_choice, and the thinking parameter may not
    # disable thinking on it, so neither may be sent.
    assert "tool_choice" not in body
    assert "tools" not in body
    assert "thinking" not in body
    assert "2-4 years" in body["messages"][0]["content"]
    assert analysis.ticker == "TEST"
    assert analysis.company_name == "Test Robotics"
    assert analysis.risks[0].source_ids == ["facts"]


def _objects(schema: dict):
    if schema.get("type") == "object":
        yield schema
        for child in schema["properties"].values():
            yield from _objects(child)
    elif schema.get("type") == "array":
        yield from _objects(schema["items"])


@pytest.mark.parametrize("schema", [CLAIMS_SCHEMA, PORTFOLIO_SCHEMA])
def test_every_schema_object_is_closed_and_fully_required(schema: dict) -> None:
    for obj in _objects(schema):
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_refusal_raises_clear_error() -> None:
    recorder = Recorder(
        200,
        _message(
            None,
            stop_reason="refusal",
            stop_details={"type": "refusal", "category": "cyber", "explanation": None},
        ),
    )
    with pytest.raises(LLMResponseError, match="declined.*cyber"):
        _adapter(recorder).analyze(_bundle())


def test_truncated_response_raises_instead_of_parsing_partial_json() -> None:
    recorder = Recorder(200, _message('{"business_model": [', stop_reason="max_tokens"))
    with pytest.raises(LLMResponseError, match="max_tokens"):
        _adapter(recorder).analyze(_bundle())


def test_invalid_json_raises_clear_error() -> None:
    recorder = Recorder(200, _message("not json"))
    with pytest.raises(LLMResponseError, match="not valid JSON"):
        _adapter(recorder).analyze(_bundle())


def test_bad_request_is_not_retried() -> None:
    recorder = Recorder(
        400, {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    )
    with pytest.raises(BadRequestError):
        _adapter(recorder, max_retries=3).analyze(_bundle())
    assert len(recorder.requests) == 1


def test_streamed_answer_is_logged_as_it_arrives(caplog: pytest.LogCaptureFixture) -> None:
    answer = json.dumps(VALID_ANALYSIS, indent=1)
    recorder = Recorder(200, _message(answer))

    with caplog.at_level(logging.INFO, logger="ai.clients.anthropic"):
        _adapter(recorder).analyze(_bundle())

    streamed = [r for r in caplog.records if r.getMessage() == "LLM stream"]
    assert len(streamed) > 1
    assert {r.stream for r in streamed} == {"answer"}
    assert "".join(r.text for r in streamed) == "".join(
        line for line in answer.splitlines() if line.strip()
    )
