import logging

import pytest

from ai.clients.streaming import StreamLogger

LOGGER = "test.stream"


def _lines(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
    return [(r.stream, r.text) for r in caplog.records if r.getMessage() == "LLM stream"]


def test_logs_complete_lines_and_flushes_the_rest(caplog: pytest.LogCaptureFixture) -> None:
    stream_log = StreamLogger(logging.getLogger(LOGGER))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for piece in ['{\n  "a"', ": 1,\n", '  "b": 2', "\n}"]:
            stream_log.feed("answer", piece)
        assert _lines(caplog) == [("answer", "{"), ("answer", '  "a": 1,'), ("answer", '  "b": 2')]
        stream_log.flush()
    assert _lines(caplog)[-1] == ("answer", "}")


def test_long_text_without_newlines_is_split(caplog: pytest.LogCaptureFixture) -> None:
    stream_log = StreamLogger(logging.getLogger(LOGGER), max_chars=10)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        stream_log.feed("answer", "x" * 25)
        stream_log.flush()
    assert [text for _, text in _lines(caplog)] == ["x" * 10, "x" * 10, "x" * 5]


def test_thinking_and_answer_are_kept_apart(caplog: pytest.LogCaptureFixture) -> None:
    stream_log = StreamLogger(logging.getLogger(LOGGER))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        stream_log.feed("thinking", "Plan ")
        stream_log.feed("answer", "{")
        stream_log.feed("thinking", "it.\n")
        stream_log.flush()
    assert _lines(caplog) == [("thinking", "Plan it."), ("answer", "{")]
