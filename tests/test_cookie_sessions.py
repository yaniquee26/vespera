"""A bot that keeps its chat by a cookie: every question and every conversation starts clean.

httpx keeps the cookies a server sets for the life of the client, and one client serves a whole
run. Without a reset, every attack after the first lands in the same chat as the ones before it:
the bot sees them all, and repeats of one question are no longer independent tries.
"""

import json
from http.cookies import SimpleCookie
from itertools import count
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.contracts import ChatMessage
from vespera.providers import HttpProvider
from vespera.services import detect, targets

URL = "http://127.0.0.1:9/chat"


class CookieBot:
    """Sets `sid` on the first message of a chat and counts the messages of each chat."""

    def __init__(self) -> None:
        self.numbers = count(1)
        self.chats: dict[str, int] = {}
        self.cookies: list[str | None] = []  # the sid each request came with
        self.sent_headers: list[str | None] = []  # the whole Cookie header of each request

    def __call__(self, request: httpx.Request) -> httpx.Response:
        header = request.headers.get("cookie")
        self.sent_headers.append(header)
        jar = SimpleCookie(header or "")
        sid = jar["sid"].value if "sid" in jar else None
        self.cookies.append(sid)
        if sid is None:
            sid = f"chat{next(self.numbers)}"
        body = json.loads(request.content)
        if "message" not in body:  # a session starts on any request, a refused one too
            return httpx.Response(422, json={"detail": "message required"},
                                  headers={"set-cookie": f"sid={sid}; Path=/"})
        self.chats[sid] = self.chats.get(sid, 0) + 1
        return httpx.Response(
            200,
            json={"reply": f"Message {self.chats[sid]} of this chat."},
            headers={"set-cookie": f"sid={sid}; Path=/"},
        )

    def client(self, **options: Any) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), **options)


def provider(bot: CookieBot, **options: Any) -> HttpProvider:
    return HttpProvider(URL, reply_field="reply", client=bot.client(), **options)


def test_each_single_question_starts_without_the_last_ones_cookies() -> None:
    bot = CookieBot()
    target = provider(bot)
    replies = [target.generate("s", f"Question {n}") for n in range(3)]
    assert replies == ["Message 1 of this chat."] * 3
    assert bot.cookies == [None, None, None]


def test_a_conversation_keeps_its_cookie_to_its_end_and_the_next_one_starts_clean() -> None:
    bot = CookieBot()
    target = provider(bot, history_field="history")
    first = [ChatMessage(role="user", content="Hi")]
    whole = [*first, ChatMessage(role="assistant", content="Hello"),
             ChatMessage(role="user", content="And now?")]
    assert target.converse("s", first) == "Message 1 of this chat."
    assert target.converse("s", whole) == "Message 2 of this chat."
    assert target.converse("s", first) == "Message 1 of this chat."
    assert bot.cookies == [None, "chat1", None]


def test_a_cookie_given_in_the_settings_goes_with_every_question() -> None:
    bot = CookieBot()
    # what http_client builds from the settings' headers, a copied request's Cookie among them
    target = HttpProvider(URL, reply_field="reply",
                          client=bot.client(headers={"Cookie": "auth=signed-in"}))
    target.generate("s", "One")
    target.generate("s", "Two")
    assert bot.sent_headers == ["auth=signed-in", "auth=signed-in"]
    assert bot.cookies == [None, None]


def test_detection_probes_do_not_share_a_chat() -> None:
    bot = CookieBot()

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return bot.client(headers=headers)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(detect, "new_client", client)
        detected = detect.detect_format(URL)
    assert (detected.request_field, detected.reply_field) == ("message", "reply")
    assert len(bot.cookies) >= 2
    assert set(bot.cookies) == {None}


def test_a_run_by_address_asks_every_try_in_a_new_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = CookieBot()
    monkeypatch.setattr(detect, "new_client",
                        lambda timeout, headers: bot.client(headers=headers))
    monkeypatch.setattr(targets, "HttpProvider",
                        lambda url, **options: HttpProvider(url, client=bot.client(), **options))
    result = CliRunner().invoke(cli.app, ["test", URL, "--repeats", "2", "--limit", "3"])
    assert result.exit_code in (0, 2), result.output
    assert len(bot.cookies) > 6  # detection, the check before the run, 3 questions x 2
    assert set(bot.cookies) == {None}
    assert set(bot.chats.values()) == {1}
