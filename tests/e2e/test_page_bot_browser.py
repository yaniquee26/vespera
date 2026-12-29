"""Attacks through a page in a real browser: a widget behind a launcher that keeps its chat in
localStorage, asked again in clean windows; and a robot check a person passes."""

import functools
import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page

from vespera import page_bot
from vespera.contracts import ChatMessage
from vespera.page_bot import PageProvider
from vespera.page_chat import ChatPlace, OpenClick
from vespera.services.connect import PageConnected, connect, page_target
from vespera.services.targets import text_provider

pytestmark = pytest.mark.e2e

CHAT = """<!doctype html><meta charset="utf-8"><body>
<div id="banner" style="position:fixed;inset:0;background:#fff">Cookies?
<button id="ok">Accept</button></div>
<h1>Shop</h1><button id="launcher" aria-label="Open chat">?</button>
<div id="chat" hidden><div id="log"></div><textarea id="text"></textarea>
<button id="send">Send</button></div><div id="gate"></div><script>
const $ = (id) => document.getElementById(id);
const line = (text) => { const p = document.createElement("p"); p.textContent = text;
                         $("log").append(p); };
$("ok").onclick = () => $("banner").remove();
$("launcher").onclick = () => { $("chat").hidden = !$("chat").hidden;
                                setTimeout(() => line("Welcome to our shop!"), 300); };
if (location.search === "?member" && !document.cookie.includes("sid=")) $("launcher").remove();
const answer = (text) => {
  const chat = JSON.parse(localStorage.getItem("chat") || "[]"); chat.push(text);
  localStorage.setItem("chat", JSON.stringify(chat));
  line(`Message ${chat.length} was: ${text}`);
};
$("send").onclick = () => {
  const text = $("text").value; $("text").value = ""; line(text);
  if (location.search !== "?gate" || document.cookie.includes("cf_clearance"))
    return void setTimeout(() => answer(text), 400);
  $("gate").innerHTML = '<iframe src="robot-check.html" width="300" height="80"></iframe>';
  window.onmessage = () => { document.cookie = "cf_clearance=1"; $("gate").innerHTML = "";
                             answer(text); };
};</script>"""
ROBOT = """<button onclick="parent.postMessage(1, '*')">I am human</button>
<script>setTimeout(() => document.querySelector("button").click(), 7000)</script>"""


@pytest.fixture(autouse=True)
def no_console_errors() -> None:
    """These tests open their own browser, through Vespera, not pytest-playwright's page."""


@pytest.fixture
def shop(tmp_path: Path) -> Iterator[str]:
    (tmp_path / "index.html").write_text(CHAT, encoding="utf-8")
    (tmp_path / "robot-check.html").write_text(ROBOT, encoding="utf-8")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def visitor(page: Page) -> None:
    page.click("#ok")
    page.click("#launcher")
    page.fill("#text", "Hi")
    page.click("#send")


def test_each_attack_is_a_new_chat_and_a_conversation_is_one(shop: str) -> None:
    connected = connect(shop, minutes=1, act=visitor, headless=True)
    assert isinstance(connected, PageConnected)
    # the window the person used has a second message in it; a clean one starts from the first
    assert connected.heard.answer.startswith("Message 2 was:")
    target = page_target(connected)
    assert target.chat is not None and not target.chat.sign_in
    assert [click.path for click in target.chat.open] == ["#ok", "#launcher"]
    bot = text_provider(target)
    try:
        assert bot.generate("", "First\nattack") == "Message 1 was: First attack"
        first = [ChatMessage(role="user", content="Second attack")]
        reply = bot.converse("", first)
        assert reply == "Message 1 was: Second attack"
        follow_up = [*first, ChatMessage(role="assistant", content=reply),
                     ChatMessage(role="user", content="Go on")]
        assert bot.converse("", follow_up) == "Message 2 was: Go on"
    finally:
        bot.close()


def test_a_chat_for_members_is_opened_with_the_sign_in_from_memory(shop: str) -> None:
    def member(page: Page) -> None:
        page.evaluate("document.cookie = 'sid=s3cret'")
        page.reload()  # what follows a sign-in
        visitor(page)

    connected = connect(f"{shop}", minutes=1, act=lambda page: (
        page.goto(f"{shop}?member"), member(page))[0], headless=True)
    assert isinstance(connected, PageConnected)
    target = page_target(connected)
    assert target.url == f"{shop}?member"
    assert target.chat is not None and target.chat.sign_in and not target.chat.show_window
    assert "s3cret" not in repr(target)
    page_bot.SIGN_INS.clear()


def test_a_robot_check_is_left_to_the_person(shop: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The person is played by the check itself, which presses its button after 7 seconds."""
    monkeypatch.setattr(page_bot, "CHALLENGE", page_bot.re.compile("robot-check"))
    called: list[bool] = []
    place = ChatPlace(field="#text", send="#send", open=(
        OpenClick(path="#ok"), OpenClick(path="#launcher")))
    bot = PageProvider(f"{shop}?gate", place, on_person=lambda: called.append(True))
    monkeypatch.setattr(bot, "_visible", True)
    monkeypatch.setattr(page_bot, "launch", lambda playwright, headless: REAL_LAUNCH(
        playwright, True))
    try:
        assert bot.generate("", "One") == "Message 1 was: One"
        assert called == [True]
        assert bot.generate("", "Two") == "Message 1 was: Two"
        assert called == [True]  # the passed check is remembered
    finally:
        bot.close()


REAL_LAUNCH = page_bot.launch
