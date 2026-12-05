import json
import logging

import httpx
import pytest

from ai.clients.deepseek import DeepSeekClient
from research.analyst import CLAIM_SECTIONS, CLAIMS_SCHEMA, SYSTEM_PROMPT, LLMAnalyst
from research.interfaces import LLMResponseError
from research.models import CompanySnapshot, ResearchBundle, SourceReference

VALID_ANALYSIS = {
    section: [{"text": "Qualitative claim.", "source_ids": ["facts"]}] for section in CLAIM_SECTIONS
}


def _chunk(delta: dict, finish_reason: str | None = None, usage: dict | None = None) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "model": "deepseek-flash",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
        "usage": usage,
    }


def _stream(content: str, finish_reason: str = "stop", pieces: int = 3) -> list[dict]:
    """The SSE chunks DeepSeek sends for ``content``: a role chunk, text pieces, then a
    final chunk with the finish reason and usage."""
    size = max(1, -(-len(content) // pieces))
    chunks = [_chunk({"role": "assistant", "content": ""})]
    chunks += [_chunk({"content": content[i : i + size]}) for i in range(0, len(content), size)]
    chunks.append(
        _chunk(
            {"content": ""},
            finish_reason=finish_reason,
            usage={"prompt_tokens": 100, "completion_tokens": 50, "prompt_cache_hit_tokens": 0},
        )
    )
    return chunks


def _sse(chunks: list[dict], done: bool = True) -> bytes:
    events = [": keep-alive\n\n"] + [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    if done:
        events.append("data: [DONE]\n\n")
    return "".join(events).encode()


class Recorder:
    def __init__(self, status: int, body: list[dict] | dict, done: bool = True) -> None:
        self.status = status
        self.body = body
        self.done = done
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.body, list):
            return httpx.Response(self.status, content=_sse(self.body, self.done))
        return httpx.Response(self.status, json=self.body)


def _adapter(recorder: Recorder, thinking: bool = False) -> LLMAnalyst:
    client = DeepSeekClient(
        api_key="test-key",
        model="deepseek-flash",
        timeout_seconds=30,
        base_url="https://deepseek.test/",
        thinking=thinking,
        transport=httpx.MockTransport(recorder),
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


def test_request_sends_json_mode_schema_and_prompts() -> None:
    recorder = Recorder(200, _stream(json.dumps(VALID_ANALYSIS)))

    analysis = _adapter(recorder).analyze(_bundle())

    (request,) = recorder.requests
    assert str(request.url) == "https://deepseek.test/chat/completions"
    assert request.headers["Authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "deepseek-flash"
    assert body["response_format"] == {"type": "json_object"}
    assert body["thinking"] == {"type": "disabled"}
    assert body["temperature"] == 0
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    system = body["messages"][0]
    assert system["role"] == "system"
    assert system["content"].startswith(SYSTEM_PROMPT)
    assert json.dumps(CLAIMS_SCHEMA) in system["content"]
    assert "JSON" in system["content"]
    assert "2-4 years" in body["messages"][1]["content"]
    assert analysis.ticker == "TEST"
    assert analysis.risks[0].source_ids == ["facts"]


def test_thinking_mode_enables_thinking_and_omits_temperature() -> None:
    recorder = Recorder(200, _stream(json.dumps(VALID_ANALYSIS)))

    _adapter(recorder, thinking=True).analyze(_bundle())

    body = json.loads(recorder.requests[0].content)
    assert body["thinking"] == {"type": "enabled"}
    assert "temperature" not in body


def test_reasoning_is_logged_as_thinking_and_kept_out_of_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    chunks = _stream(json.dumps(VALID_ANALYSIS))
    chunks.insert(1, _chunk({"reasoning_content": "Reading the facts.\n"}))
    recorder = Recorder(200, chunks)

    with caplog.at_level(logging.INFO, logger="ai.clients.deepseek"):
        analysis = _adapter(recorder, thinking=True).analyze(_bundle())

    streamed = [r for r in caplog.records if r.getMessage() == "LLM stream"]
    assert streamed[0].stream == "thinking"
    assert streamed[0].text == "Reading the facts."
    assert analysis.risks[0].source_ids == ["facts"]


def test_truncated_output_raises() -> None:
    recorder = Recorder(200, _stream('{"business_model": [', finish_reason="length"))
    with pytest.raises(LLMResponseError, match="max_tokens"):
        _adapter(recorder).analyze(_bundle())


def test_content_filter_raises() -> None:
    recorder = Recorder(200, _stream("", finish_reason="content_filter"))
    with pytest.raises(LLMResponseError, match="declined"):
        _adapter(recorder).analyze(_bundle())


def test_blank_json_mode_answer_raises() -> None:
    # JSON mode replaces non-JSON output with spaces, so content can be blank with "stop".
    recorder = Recorder(200, _stream("   "))
    with pytest.raises(LLMResponseError, match="no structured result"):
        _adapter(recorder).analyze(_bundle())


def test_invalid_json_raises() -> None:
    recorder = Recorder(200, _stream("not json"))
    with pytest.raises(LLMResponseError, match="not valid JSON"):
        _adapter(recorder).analyze(_bundle())


def test_stream_without_done_raises() -> None:
    recorder = Recorder(200, _stream(json.dumps(VALID_ANALYSIS)), done=False)
    with pytest.raises(LLMResponseError, match="ended before"):
        _adapter(recorder).analyze(_bundle())


def test_error_in_stream_raises() -> None:
    recorder = Recorder(200, [{"error": {"message": "overloaded"}}])
    with pytest.raises(LLMResponseError, match="overloaded"):
        _adapter(recorder).analyze(_bundle())


@pytest.mark.parametrize(
    ("status", "hint"),
    [(401, "DEEPSEEK_API_KEY"), (402, "balance"), (422, "DEEPSEEK_MODEL")],
)
def test_client_errors_name_the_fix(status: int, hint: str) -> None:
    recorder = Recorder(status, {"error": {"message": "nope", "type": "invalid_request_error"}})
    with pytest.raises(LLMResponseError, match=hint) as raised:
        _adapter(recorder).analyze(_bundle())
    assert "nope" in str(raised.value)
    assert "test-key" not in str(raised.value)
    assert len(recorder.requests) == 1


def test_server_error_is_not_retried() -> None:
    recorder = Recorder(503, {"error": {"message": "busy"}})
    with pytest.raises(httpx.HTTPStatusError):
        _adapter(recorder).analyze(_bundle())
    assert len(recorder.requests) == 1
