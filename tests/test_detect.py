"""Finding where a bot takes the question and where it puts the answer, from its address alone."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from vespera.services import detect
from vespera.services.detect import (
    REQUEST_FIELDS,
    Detected,
    DetectionFailed,
    address_target,
    detect_format,
    find_reply_field,
    is_address,
    shown_address,
)
from vespera.services.errors import ServiceError

URL = "http://127.0.0.1:9/chat"

Handler = Callable[[dict[str, Any], httpx.Request], httpx.Response]


def use_bot(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> list[dict[str, Any]]:
    """Route detection to a fake bot; returns the list of bodies it received."""
    seen: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        return handler(body, request)

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    monkeypatch.setattr(detect, "new_client", client)
    return seen


def test_is_address() -> None:
    assert is_address("http://localhost:8000/chat")
    assert is_address("https://bot.md/api")
    assert not is_address("gemini:gemini-3.5-flash-lite")
    assert not is_address("qwen2.5:7b")


def reads(field: str, answer: Any) -> Handler:
    """A bot that reads only `field` and answers a body without it with HTTP 422."""

    def bot(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if field not in body:
            return httpx.Response(422, json={"detail": f"{field} required"})
        return httpx.Response(200, json=answer)

    return bot


def test_finds_message_and_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, reads("message", {"reply": "Hi there"}))
    assert detect_format(URL) == Detected("message", "reply")
    assert seen == [{detect.BASELINE_FIELD: "Hello"}, {"message": "Hello"}]


def test_tries_next_request_field(monkeypatch: pytest.MonkeyPatch) -> None:
    def bot(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if "question" in body:
            return httpx.Response(200, json={"answer": "ok"})
        return httpx.Response(422, json={"detail": "field required"})

    seen = use_bot(monkeypatch, bot)
    assert detect_format(URL) == Detected("question", "answer")
    assert len(seen) == 3  # the baseline, "message", "question"


def test_openai_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {"id": "x", "choices": [{"message": {"role": "assistant", "content": "ok"}}]}
    use_bot(monkeypatch, reads("message", answer))
    assert detect_format(URL).reply_field == "choices.0.message.content"


def test_only_text_leaf(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {"data": {"bot_text": "ok", "id": 7}}
    use_bot(monkeypatch, reads("message", answer))
    assert detect_format(URL).reply_field == "data.bot_text"


def test_echo_is_not_a_reply() -> None:
    assert find_reply_field({"message": "Hello", "answer": "Hi"}, "Hello") == "answer"
    assert find_reply_field({"message": "Hello"}, "Hello") is None
    assert find_reply_field({"a": "one", "b": "two"}, "Hello") is None  # two guesses: no guess
    assert find_reply_field({"reply": "   "}, "Hello") is None


def test_echo_only_bot_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda body, _: httpx.Response(200, json=dict(body)))
    with pytest.raises(DetectionFailed):
        detect_format(URL)


def test_needs_key_stops_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, lambda body, _: httpx.Response(401, json={"error": "no key"}))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL)
    assert len(seen) == 1
    assert caught.value.tip is not None and "--api-key-env" in caught.value.tip


def test_unreachable_stops_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def bot(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
        calls.append(body)
        raise httpx.ConnectError("refused", request=request)

    use_bot(monkeypatch, bot)
    with pytest.raises(ServiceError) as caught:
        detect_format(URL)
    assert len(calls) == 1
    assert "nothing answers" in str(caught.value)
    assert caught.value.tip is not None and "start the bot" in caught.value.tip


def test_gives_up_after_every_common_name(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, lambda body, _: httpx.Response(422, text="field required"))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL)
    assert len(seen) == 1 + len(REQUEST_FIELDS)  # the baseline and every common name
    for field in REQUEST_FIELDS:
        assert f'"{field}"' in str(caught.value)
    assert "HTTP 422" in str(caught.value)
    assert caught.value.tip is not None and "vespera init" in caught.value.tip


def test_a_web_page_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda body, _: httpx.Response(200, text="<html>hi</html>"))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL)
    assert str(caught.value) == "what answers at http://127.0.0.1:9/chat is a web page, not a bot"
    assert "vespera connect http://127.0.0.1:9/chat" in (caught.value.tip or "")


def test_excerpt_is_short(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda body, _: httpx.Response(500, text="x" * 5000))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL)
    assert "x" * 201 not in str(caught.value)


def test_query_string_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    assert shown_address("https://b.md/chat?key=abc") == "https://b.md/chat"
    assert shown_address("https://user:pw@b.md:8443/chat") == "https://b.md:8443/chat"
    use_bot(monkeypatch, lambda body, _: httpx.Response(422, text="no"))
    with pytest.raises(DetectionFailed) as caught:
        detect_format("https://b.md/chat?key=abc")
    assert "abc" not in str(caught.value)


def test_key_is_sent_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_KEY", "s3cret")

    def bot(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != "Bearer s3cret":
            return httpx.Response(401)
        return reads("message", {"reply": "ok"})(body, request)

    use_bot(monkeypatch, bot)
    target, found = address_target(URL, "BOT_KEY")
    assert found == Detected("message", "reply")
    assert target.type == "http"
    assert target.url == URL
    assert target.request_field == "message"
    assert target.reply_field == "reply"
    assert target.api_key_env == "BOT_KEY"
    assert "s3cret" not in repr(target) and "s3cret" not in repr(found)


def test_missing_key_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BOT_KEY", raising=False)
    with pytest.raises(ServiceError) as caught:
        address_target(URL, "BOT_KEY")
    assert "BOT_KEY" in str(caught.value)


def test_a_bare_text_or_number_answer_has_no_field() -> None:
    assert find_reply_field("Hi there", "Hello") is None
    assert find_reply_field(42, "Hello") is None
    assert find_reply_field([{"text": "ok"}], "Hello") == "0.text"


def test_a_bot_that_ignores_the_field_is_not_taken(monkeypatch: pytest.MonkeyPatch) -> None:
    def lenient(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        question = body.get("question", "")
        reply = f"About {question}: all is fine." if question else "Sorry, I did not get that."
        return httpx.Response(200, json={"answer": reply})

    seen = use_bot(monkeypatch, lenient)
    assert detect_format(URL) == Detected("question", "answer")
    assert len(seen) <= 7


def test_a_bot_that_answers_the_same_whatever_is_sent_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_bot(monkeypatch, lambda body, _: httpx.Response(200, json={"answer": "Sorry."}))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL)
    assert "same answer" in str(caught.value)


def test_a_refused_key_points_at_the_header(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda body, _: httpx.Response(403))
    with pytest.raises(DetectionFailed) as caught:
        detect_format(URL, "wrong-key")
    assert "refused the key" in str(caught.value) and "wrong-key" not in str(caught.value)
    assert caught.value.tip is not None and "api_key_header" in caught.value.tip


# ---------------------------------------------------------------- hints in an error


def hint(text: str, status: int = 422) -> list[str]:
    return detect.hinted_fields(httpx.Response(status, text=text))


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ('{"error": "msg required"}', ["msg"]),
        ('"question" is required', ["question"]),
        ("Missing field: prompt_text", ["prompt_text"]),
        ("missing parameter `user_text`", ["user_text"]),
        ("Bad request: field is required", []),  # no name in it
        ("Internal error", []),
        ('{"detail": "unused_field is missing"}', []),  # our own probe is not a hint
    ],
)
def test_a_rejected_request_can_name_the_field_it_wanted(text: str, fields: list[str]) -> None:
    assert hint(text) == fields


def test_fastapi_names_the_missing_field_in_detail() -> None:
    body = {"detail": [
        {"type": "missing", "loc": ["body", "user_text"], "msg": "Field required"},
        {"type": "string_type", "loc": ["body", "lang"], "msg": "Input should be a string"},
        {"type": "missing", "loc": ["body", "user_text"], "msg": "Field required"},
    ]}
    assert detect.hinted_fields(httpx.Response(422, json=body)) == ["user_text"]


def test_a_field_named_in_the_first_error_is_tried_first(monkeypatch: pytest.MonkeyPatch) -> None:
    def bot(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if "chat_text" not in body:
            return httpx.Response(422, json={"error": "chat_text required"})
        return httpx.Response(200, json={"ok": True, "data": {"text": "Hi"}})

    seen = use_bot(monkeypatch, bot)
    assert detect_format(URL) == Detected("chat_text", "data.text")
    assert seen == [{detect.BASELINE_FIELD: "Hello"}, {"chat_text": "Hello"}]


def test_a_field_named_by_a_later_error_jumps_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    def bot(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if detect.BASELINE_FIELD in body:
            return httpx.Response(400, text="bad request")
        if "ask" not in body:
            return httpx.Response(422, json={"error": "missing field: ask"})
        return httpx.Response(200, json={"reply": "Hi"})

    seen = use_bot(monkeypatch, bot)
    assert detect_format(URL) == Detected("ask", "reply")
    assert seen[1:] == [{"message": "Hello"}, {"ask": "Hello"}]


def test_new_common_names_are_found(monkeypatch: pytest.MonkeyPatch) -> None:
    for field in ("msg", "content", "user_input", "user_message", "q"):
        seen = use_bot(monkeypatch, lambda body, _, f=field: (
            httpx.Response(200, json={"answer": "Hi"}) if f in body
            else httpx.Response(400, text="bad request")))
        assert detect_format(URL) == Detected(field, "answer")
        assert seen[-1] == {field: "Hello"}


def test_hints_cannot_make_detection_endless(monkeypatch: pytest.MonkeyPatch) -> None:
    count = iter(range(1000))
    seen = use_bot(monkeypatch, lambda body, _: httpx.Response(
        422, json={"error": f"field_{next(count)} required"}))
    with pytest.raises(DetectionFailed):
        detect_format(URL)
    assert len(seen) == 1 + detect.MAX_TRIES


def test_a_hinted_common_name_is_asked_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    def bot(body: dict[str, Any], _: httpx.Request) -> httpx.Response:
        if "question" in body:
            return httpx.Response(200, json={"reply": "Hi"})
        return httpx.Response(422, json={"error": "message required"})  # a misleading hint

    seen = use_bot(monkeypatch, bot)
    assert detect_format(URL) == Detected("question", "reply")
    assert seen[1:] == [{"message": "Hello"}, {"question": "Hello"}]
