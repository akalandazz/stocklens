import json
import logging

import httpx
import pytest

from ai.clients.ollama import OllamaClient
from research.analyst import CLAIM_SECTIONS, CLAIMS_SCHEMA, SYSTEM_PROMPT, LLMAnalyst
from research.interfaces import LLMResponseError
from research.models import CompanySnapshot, ResearchBundle, SourceReference

VALID_ANALYSIS = {
    section: [{"text": "Qualitative claim.", "source_ids": ["facts"]}] for section in CLAIM_SECTIONS
}


def _chat(
    content: str, done_reason: str = "stop", prompt_tokens: int = 100, pieces: int = 3
) -> list[dict]:
    """The streamed chunks Ollama sends for ``content``: text pieces, then a final
    empty chunk with ``done`` and the token counts."""
    size = max(1, -(-len(content) // pieces))
    chunks: list[dict] = [
        {"message": {"role": "assistant", "content": content[i : i + size]}, "done": False}
        for i in range(0, len(content), size)
    ]
    chunks.append(
        {
            "model": "qwen3:latest",
            "message": {"role": "assistant", "content": ""},
            "done": True,
            "done_reason": done_reason,
            "prompt_eval_count": prompt_tokens,
            "eval_count": 50,
        }
    )
    return chunks


class Recorder:
    def __init__(self, status: int, body: dict | list[dict]) -> None:
        self.status = status
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.body, list):
            ndjson = "".join(json.dumps(chunk) + "\n" for chunk in self.body)
            return httpx.Response(self.status, content=ndjson.encode())
        return httpx.Response(self.status, json=self.body)


def _adapter(recorder: Recorder, num_ctx: int = 32_768) -> LLMAnalyst:
    client = OllamaClient(
        base_url="http://ollama.test:11434/",
        model="qwen3:latest",
        timeout_seconds=30,
        num_ctx=num_ctx,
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


def test_request_sends_schema_context_window_and_prompts() -> None:
    recorder = Recorder(200, _chat(json.dumps(VALID_ANALYSIS)))

    analysis = _adapter(recorder).analyze(_bundle())

    (request,) = recorder.requests
    assert str(request.url) == "http://ollama.test:11434/api/chat"
    body = json.loads(request.content)
    assert body["model"] == "qwen3:latest"
    assert body["format"] == CLAIMS_SCHEMA
    assert body["stream"] is True
    assert body["think"] is False
    assert body["options"]["num_ctx"] == 32_768
    assert body["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert "2-4 years" in body["messages"][1]["content"]
    assert analysis.ticker == "TEST"
    assert analysis.risks[0].source_ids == ["facts"]


def test_missing_model_gives_pull_instruction() -> None:
    recorder = Recorder(404, {"error": "model 'qwen3:latest' not found"})
    with pytest.raises(LLMResponseError, match="ollama pull qwen3:latest"):
        _adapter(recorder).analyze(_bundle())
    assert len(recorder.requests) == 1


def test_truncated_output_raises() -> None:
    recorder = Recorder(200, _chat('{"business_model": [', done_reason="length"))
    with pytest.raises(LLMResponseError, match="OLLAMA_NUM_CTX"):
        _adapter(recorder).analyze(_bundle())


def test_full_context_window_raises_instead_of_using_a_cut_prompt() -> None:
    recorder = Recorder(200, _chat(json.dumps(VALID_ANALYSIS), prompt_tokens=4096))
    with pytest.raises(LLMResponseError, match="context window"):
        _adapter(recorder, num_ctx=4096).analyze(_bundle())


def test_invalid_json_raises() -> None:
    recorder = Recorder(200, _chat("not json"))
    with pytest.raises(LLMResponseError, match="not valid JSON"):
        _adapter(recorder).analyze(_bundle())


def test_server_error_is_not_retried() -> None:
    recorder = Recorder(500, {"error": "boom"})
    with pytest.raises(httpx.HTTPStatusError):
        _adapter(recorder).analyze(_bundle())
    assert len(recorder.requests) == 1


def test_streamed_output_is_logged_as_it_arrives(caplog: pytest.LogCaptureFixture) -> None:
    answer = json.dumps(VALID_ANALYSIS, indent=1)
    chunks = _chat(answer)
    chunks.insert(0, {"message": {"role": "assistant", "thinking": "Reading the facts.\n"}})
    recorder = Recorder(200, chunks)

    with caplog.at_level(logging.INFO, logger="ai.clients.ollama"):
        _adapter(recorder).analyze(_bundle())

    streamed = [r for r in caplog.records if r.getMessage() == "LLM stream"]
    assert streamed[0].stream == "thinking"
    assert streamed[0].text == "Reading the facts."
    answer_lines = [r.text for r in streamed if r.stream == "answer"]
    assert len(answer_lines) > 1
    assert "".join(answer_lines) == "".join(line for line in answer.splitlines() if line.strip())


def test_error_in_stream_raises() -> None:
    recorder = Recorder(200, [{"error": "model runner crashed"}])
    with pytest.raises(LLMResponseError, match="model runner crashed"):
        _adapter(recorder).analyze(_bundle())


def test_stream_without_final_chunk_raises() -> None:
    recorder = Recorder(200, _chat(json.dumps(VALID_ANALYSIS))[:-1])
    with pytest.raises(LLMResponseError, match="ended before"):
        _adapter(recorder).analyze(_bundle())
