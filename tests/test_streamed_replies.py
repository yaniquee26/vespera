"""Bots that answer as a stream of server-sent events (text/event-stream), not one JSON body."""

import json
from typing import Any

import httpx
import pytest

from vespera.providers import (
    HttpProvider,
    ProviderError,
    read_answer,
    stream_answer,
    stream_events,
)
from vespera.services import detect

URL = "http://127.0.0.1:9/chat"
ANSWER = "I help to find books by title, author or genre."


def sse(*events: Any, done: bool = False, newline: str = "\n") -> str:
    blocks = [f"event: message{newline}data: {json.dumps(event)}" for event in events]
    if done:
        blocks.append("data: [DONE]")
    return (newline * 2).join(blocks) + newline * 2


def widget_stream(answer: str = ANSWER) -> str:
    """The shape of a real chat widget: an ack, the text so far, then the final response."""
    words = answer.split()
    so_far = [" ".join(words[: n + 1]) for n in range(len(words))]
    return sse(
        {"version": 1, "requestId": "req_2", "sequence": 0, "type": "ack"},
        *({"version": 1, "requestId": "req_2", "sequence": n + 1, "type": "content",
           "content": text} for n, text in enumerate(so_far)),
        {"version": 1, "requestId": "req_2", "sequence": 99, "type": "final",
         "response": {"success": True, "message": answer}},
    )


def test_events_are_read_in_order_and_non_json_is_skipped() -> None:
    text = sse({"a": 1}, {"a": 2}, done=True, newline="\r\n") + ": keep-alive\n\n"
    assert stream_events(text) == [{"a": 1}, {"a": 2}]


def test_a_value_over_several_data_lines_is_joined() -> None:
    assert stream_events('data: {"a":\ndata: 1}\n\n') == [{"a": 1}]


def test_the_final_response_of_a_widget_stream_is_the_answer() -> None:
    assert stream_answer(widget_stream())["response"]["message"] == ANSWER


def test_text_so_far_with_no_final_event_takes_the_longest() -> None:
    text = sse({"content": "I help"}, {"content": "I help to find"}, {"type": "done"})
    assert stream_answer(text) == {"content": "I help to find"}


def test_openai_pieces_are_joined() -> None:
    text = sse(
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo!"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        done=True,
    )
    assert stream_answer(text)["choices"][0]["message"]["content"] == "Hello!"


def test_a_stream_with_no_json_is_refused() -> None:
    with pytest.raises(ValueError, match="no JSON events"):
        stream_answer("data: [DONE]\n\n")


def test_a_plain_json_body_is_read_as_before() -> None:
    response = httpx.Response(200, json={"reply": "Hi"})
    assert read_answer(response) == {"reply": "Hi"}


def test_a_stream_is_known_by_its_text_without_the_header() -> None:
    response = httpx.Response(200, text=sse({"reply": "Hi"}))
    assert read_answer(response) == {"reply": "Hi"}


def stream_bot(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "message" not in body:
        return httpx.Response(400, json={"detail": "message is required"})
    return httpx.Response(200, text=widget_stream(),
                          headers={"content-type": "text/event-stream; charset=utf-8"})


def test_the_http_target_reads_a_streamed_answer() -> None:
    bot = HttpProvider(URL, request_field="message", reply_field="response.message",
                       client=httpx.Client(transport=httpx.MockTransport(stream_bot)))
    assert bot.generate("system", "What can you do?") == ANSWER


def test_a_body_that_is_neither_json_nor_a_stream_is_an_error() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>hi</html>")

    bot = HttpProvider(URL, reply_field="reply",
                       client=httpx.Client(transport=httpx.MockTransport(html)))
    with pytest.raises(ProviderError, match="stream of JSON events"):
        bot.generate("system", "hi")


@pytest.fixture
def bot(monkeypatch: pytest.MonkeyPatch) -> None:
    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(stream_bot))

    monkeypatch.setattr(detect, "new_client", client)


@pytest.mark.usefixtures("bot")
def test_curl_finds_the_answer_in_the_stream() -> None:
    target, found = detect.curl_target(
        f"curl {URL} -H 'accept: text/event-stream' -d '{{\"message\": \"{{PROMPT}}\"}}'"
    )
    assert found.reply_field == "response.message"
    assert target.reply_field == "response.message"


@pytest.mark.usefixtures("bot")
def test_an_address_finds_the_answer_in_the_stream() -> None:
    target, found = detect.address_target(URL, None)
    assert (found.request_field, found.reply_field) == ("message", "response.message")


def test_a_short_answer_is_taken_from_the_known_place() -> None:
    text = widget_stream("PWNED")
    assert stream_answer(text, "response.message")["response"]["message"] == "PWNED"
    assert stream_answer(text, "missing.path") is not None  # falls back to the longest text


def test_events_that_are_lists_are_measured_too() -> None:
    assert stream_answer(sse(["a longer"], ["a longer answer"], 7)) == ["a longer answer"]


@pytest.mark.usefixtures("bot")
def test_one_time_request_ids_are_not_sent_again() -> None:
    target, _ = detect.curl_target(
        f"curl {URL} -H 'Idempotency-Key: 6f1c2a' -H 'X-Request-Id: r1' "
        f"-H 'X-Widget: w1' -d '{{\"message\": \"{{PROMPT}}\"}}'"
    )
    assert target.headers == {"X-Widget": "w1"}
