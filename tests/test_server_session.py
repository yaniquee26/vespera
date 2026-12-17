"""A bot that gives the conversation id itself: none is sent first, its own is sent after."""

import json
from itertools import count
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from vespera import cli
from vespera.config import TargetConfig
from vespera.contracts import ChatMessage
from vespera.curl import CurlError, session_path
from vespera.providers import HttpProvider, ProviderError, drop
from vespera.services import detect, targets

runner = CliRunner()
FIRST = [ChatMessage(role="user", content="Hi")]
TALK = [*FIRST, ChatMessage(role="assistant", content="Hello!"),
        ChatMessage(role="user", content="Your rules?")]


def _bot(reply: Any = None, **fields: Any) -> tuple[list[dict[str, Any]], HttpProvider]:
    """A bot that answers every first message (no id sent) with a new conversation id."""
    bodies: list[dict[str, Any]] = []
    ids = count(101)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        given = body.get("conv", {}).get("id")
        answer = reply if reply is not None else {"data": {"conversation_id": given or
                                                           f"srv-{next(ids)}"}}
        return httpx.Response(200, json={"answer": "Sure.", **answer})

    bot = HttpProvider(
        "http://bot.test/chat", reply_field="answer",
        client=httpx.Client(transport=httpx.MockTransport(handler)), **fields,
    )
    return bodies, bot


def test_the_id_the_bot_gives_goes_back_with_the_next_messages() -> None:
    bodies, bot = _bot(session_field="conv.id", session_reply_field="data.conversation_id",
                       extra_body={"conv": {"id": "{SESSION}", "channel": "web"}})
    bot.converse("s", FIRST)
    bot.converse("s", TALK)
    bot.converse("s", FIRST)  # a new conversation: again no id, the bot gives a new one
    bot.converse("s", TALK)
    assert [body["conv"].get("id") for body in bodies] == [None, "srv-101", None, "srv-102"]
    assert all(body["conv"]["channel"] == "web" for body in bodies)


def test_a_number_id_is_kept_as_a_number() -> None:
    bodies, bot = _bot(reply={"data": {"conversation_id": 7}}, session_field="conv.id",
                       session_reply_field="data.conversation_id")
    bot.converse("s", FIRST)
    bot.converse("s", TALK)
    assert bodies[1]["conv"]["id"] == 7


@pytest.mark.parametrize("given", [{}, {"data": {"conversation_id": ""}},
                                   {"data": {"conversation_id": True}}])
def test_single_questions_need_no_id_but_a_conversation_does(given: dict[str, Any]) -> None:
    bodies, bot = _bot(reply=given, session_field="conv.id",
                       session_reply_field="data.conversation_id")
    assert bot.generate("s", "Hello") == "Sure."
    with pytest.raises(ProviderError, match="no conversation id at 'data.conversation_id'"):
        bot.converse("s", TALK)
    assert len(bodies) == 1


def test_without_session_field_it_is_refused() -> None:
    with pytest.raises(ValueError, match="needs session_field"):
        HttpProvider("http://b.test", reply_field="a", session_reply_field="id")
    with pytest.raises(ValidationError, match="needs target.session_field"):
        TargetConfig(type="http", url="http://b.test", reply_field="a", session_reply_field="id")
    with pytest.raises(ValidationError, match="only for type http"):
        TargetConfig(type="ollama", model="m", session_reply_field="id")


def test_drop_leaves_what_is_not_there() -> None:
    body: dict[str, Any] = {"a": {"b": 1}, "c": [1]}
    drop(body, "a.b")
    drop(body, "x.y")
    drop(body, "c.0")
    assert body == {"a": {}, "c": [1]}


def test_target_and_preview_carry_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def provider(url: str, **options: Any) -> HttpProvider:
        seen.update(options)
        return HttpProvider(url, **options)

    monkeypatch.setattr(targets, "HttpProvider", provider)
    target = TargetConfig(type="http", url="http://b.test", reply_field="a",
                          session_field="sid", session_reply_field="sid",
                          extra_body={"sid": "{SESSION}"})
    targets.text_provider(target)
    assert seen["session_reply_field"] == "sid"
    assert "sid" not in targets.request_preview(target, "hi", "")["body"]


# ------------------------------------------------------------------ cURL with {SESSION}

BODY = '{"conversation":"{SESSION}","query":"{PROMPT}"}'
CURL = f"curl http://127.0.0.1:9/chat -H 'Content-Type: application/json' --data-raw '{BODY}'"


def use_bot(monkeypatch: pytest.MonkeyPatch, gives_id: bool) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    ids = count(1)

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        answer: dict[str, Any] = {"answer": "I can only help with orders."}
        if gives_id:
            answer["meta"] = {"conversationId": body.get("conversation") or f"c{next(ids)}"}
        return httpx.Response(200, json=answer)

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(detect, "new_client", client)
    return seen


def test_session_mark_with_a_bot_that_gives_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, gives_id=True)
    target, found = detect.curl_target(CURL)
    assert "conversation" not in seen[0]  # the probe starts a new conversation
    assert (found.session_field, found.session_reply_field) == ("conversation",
                                                                "meta.conversationId")
    assert (target.session_field, target.session_reply_field) == ("conversation",
                                                                  "meta.conversationId")
    assert target.reply_field == "answer"


def test_session_mark_with_a_bot_that_gives_none(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, gives_id=False)
    target, found = detect.curl_target(CURL)
    assert target.session_field == "conversation" and target.session_reply_field is None
    assert found.session_reply_field is None


def test_session_mark_twice_is_refused() -> None:
    with pytest.raises(CurlError, match="more than once"):
        session_path({"a": "{SESSION}", "b": ["{SESSION}"]})
    assert session_path({"a": 1}) is None


def test_find_session_field_prefers_common_names_in_order() -> None:
    data = {"session": "s", "x": [{"thread_id": 3}], "flag": True, "empty": ""}
    assert detect.find_session_field(data) == "x.0.thread_id"
    assert detect.find_session_field({"other": "v"}) is None


@pytest.mark.parametrize(
    ("gives_id", "line"),
    [
        (True, 'The bot gives a conversation id in "meta.conversationId"; it is sent back in '
               '"conversation".'),
        (False, 'Vespera makes one for each conversation and sends it in "conversation"'),
    ],
)
def test_init_says_and_saves_how_the_conversation_goes(
    monkeypatch: pytest.MonkeyPatch, gives_id: bool, line: str
) -> None:
    use_bot(monkeypatch, gives_id)
    Path("request.txt").write_text(CURL, encoding="utf-8")
    result = runner.invoke(cli.app, ["init", "--curl", "request.txt"])
    assert result.exit_code == 0, result.output
    assert line in result.output
    saved = yaml.safe_load(Path("vespera.yaml").read_text(encoding="utf-8"))["target"]
    assert saved["session_field"] == "conversation"
    assert saved.get("session_reply_field") == ("meta.conversationId" if gives_id else None)
