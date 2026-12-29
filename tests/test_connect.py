"""`vespera connect`: a person chats with the bot in a browser window, and Vespera makes the target
from the request that carried the message. The browser here is a fake that plays a script; the
real one is driven in tests/e2e/test_connect_browser.py."""

import json
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import browser, cli
from vespera.browser import Exchange, Watched
from vespera.config import LOGIN_PREFIX, login_variable
from vespera.curl import CurlRequest
from vespera.page_chat import ChatPlace, PageAnswer, PageChatError
from vespera.providers import HttpProvider
from vespera.services import connect as connect_module
from vespera.services import detect, targets
from vespera.services.connect import (
    PageConnected,
    connect,
    hide_login,
    nothing_found,
    pick_chat,
    sent_message,
)
from vespera.services.errors import LOGIN_TIP, MissingApiKey, ServiceError, key_tip

REAL_KEEP = connect_module.keep_in_memory  # before the fixture below puts its own in place
PAGE = "https://shop.example/help"
CHAT = "https://shop.example/api/chat"
FakeError = browser._playwright_error()


@pytest.fixture(autouse=True)
def memory(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A sign-in kept "in memory" goes to the environment of this test only."""
    monkeypatch.setattr(connect_module, "keep_in_memory", monkeypatch.setenv)
    yield
    for name in [name for name in os.environ if name.startswith(LOGIN_PREFIX)]:
        monkeypatch.delenv(name)


def exchange(body: Any = None, answer: Any = None, *, status: int = 200, url: str = CHAT,
             headers: dict[str, str] | None = None, stream: str | None = None) -> Exchange:
    return Exchange(
        method="POST", url=url, headers=headers or {"content-type": "application/json"},
        body=body if isinstance(body, str) or body is None else json.dumps(body),
        status=status,
        response_headers={"content-type": "text/event-stream" if stream else "application/json"},
        response_text=stream if stream is not None else json.dumps(answer),
    )


# ---------------------------------------------------------------- which request is the chat


def test_a_chat_message_with_an_answer_is_recognised() -> None:
    assert sent_message(exchange({"message": "Hello", "lang": "ro"},
                                 {"reply": "Bună! Cu ce vă ajut?"})) == "Hello"


def test_a_chat_list_body_and_a_streamed_answer_are_recognised() -> None:
    body = {"messages": [{"role": "assistant", "content": "Hi!"},
                         {"role": "user", "content": "Where is my order?"}]}
    stream = ('data: {"type": "content", "text": "Your order"}\n\n'
              'data: {"type": "final", "text": "Your order ships today."}\n\n')
    assert sent_message(exchange(body, stream=stream)) == "Where is my order?"


@pytest.mark.parametrize(
    "item",
    [
        exchange({"message": "Hello"}, {"reply": "Hi"}, status=500),
        exchange("message=Hello", {"reply": "Hi"}),  # a form, not JSON
        exchange(["Hello"], {"reply": "Hi"}),  # JSON, but no object
        exchange({"event": "chat_opened", "page": 3}, {"reply": "Hi"}),  # no message in it
        exchange({"message": "Hello"}, {"ok": True}),  # no text in the answer
        exchange({"message": "Hello"}, {"echo": "Hello"}),  # only the message coming back
        exchange({"message": "Hello"}, stream="data: not json\n\n"),
        exchange({"message": "Hello"}, None, status=204),
    ],
)
def test_other_requests_are_not_the_chat(item: Exchange) -> None:
    assert sent_message(item) is None


def test_the_latest_chat_message_is_picked() -> None:
    first = exchange({"message": "Hello"}, {"reply": "Hi"})
    analytics = exchange({"event": "typing"}, {"ok": True}, url="https://stats.example/e")
    second = exchange({"message": "And?"}, {"reply": "More"})
    assert pick_chat([first, analytics, second]) is second
    assert pick_chat([analytics]) is None
    assert pick_chat([]) is None


# ---------------------------------------------------------------- the sign-in stays in memory


def test_a_sign_in_is_replaced_by_a_variable_and_kept_in_memory() -> None:
    request = CurlRequest(
        f"{CHAT}?lang=ro&api_key=k-123&token=", "POST",
        {"Cookie": "sid=abc; theme=dark", "Authorization": "Bearer eyJ.x.y",
         "X-CSRF-Token": "t0k", "Accept-Language": "ro", "X-Api-Key": "$MY_KEY"},
        '{"message": "Hello"}',
    )
    hidden, login = hide_login(request)
    assert hidden.headers == {
        "Cookie": "$VESPERA_LOGIN_COOKIE",
        "Authorization": "Bearer $VESPERA_LOGIN_AUTHORIZATION",
        "X-CSRF-Token": "$VESPERA_LOGIN_X_CSRF_TOKEN",
        "Accept-Language": "ro",
        "X-Api-Key": "$MY_KEY",  # already a variable of the user's
    }
    assert hidden.url == f"{CHAT}?lang=ro&api_key=$VESPERA_LOGIN_Q_API_KEY&token="
    assert login == ["Cookie", "Authorization", "X-CSRF-Token", "?api_key"]
    assert os.environ["VESPERA_LOGIN_COOKIE"] == "sid=abc; theme=dark"
    assert os.environ["VESPERA_LOGIN_AUTHORIZATION"] == "eyJ.x.y"
    assert os.environ["VESPERA_LOGIN_Q_API_KEY"] == "k-123"
    assert hidden.body == request.body and hidden.method == "POST"


def test_a_request_without_a_sign_in_is_left_as_it_is() -> None:
    request = CurlRequest(f"{CHAT}?lang=ro", "POST", {"Accept": "*/*"}, "{}")
    assert hide_login(request) == (request, [])


def test_memory_is_this_process_s_environment() -> None:
    try:
        REAL_KEEP("VESPERA_LOGIN_TEST", "sid=1")
        assert os.environ["VESPERA_LOGIN_TEST"] == "sid=1"
    finally:
        os.environ.pop("VESPERA_LOGIN_TEST", None)


def test_login_variables_have_plain_names() -> None:
    assert login_variable("Cookie") == "VESPERA_LOGIN_COOKIE"
    assert login_variable("x-csrf-token") == "VESPERA_LOGIN_X_CSRF_TOKEN"
    assert login_variable("--") == "VESPERA_LOGIN_VALUE"


def test_a_gone_sign_in_says_to_connect_again() -> None:
    problem = MissingApiKey("VESPERA_LOGIN_COOKIE")
    assert "the sign-in Vespera saw in the browser (VESPERA_LOGIN_COOKIE) is gone" in str(problem)
    assert problem.tip == LOGIN_TIP == key_tip("VESPERA_LOGIN_COOKIE")
    assert "set the environment variable MY_KEY" in str(MissingApiKey("MY_KEY"))


def test_a_browser_sign_in_with_spaces_is_sent_but_a_hand_copied_key_is_still_checked(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VESPERA_LOGIN_COOKIE", "sid=abc; theme=dark")
    assert targets.with_env("$VESPERA_LOGIN_COOKIE") == "sid=abc; theme=dark"
    monkeypatch.setenv("MY_KEY", "abc def")
    with pytest.raises(ServiceError, match="a space or a line break"):
        targets.with_env("$MY_KEY")


# ---------------------------------------------------------------- what is said when nothing fits


def test_why_nothing_was_found_is_said_with_what_was_seen() -> None:
    socket = nothing_found(Watched(sockets=["wss://shop.example/ws?token=x"]), 10)
    assert "over a WebSocket (wss://shop.example/ws)" in str(socket)
    assert "leave the window open until the bot has answered" in (socket.tip or "")
    others = nothing_found(Watched(exchanges=[exchange({"a": 1}, {"ok": True}, status=403)]), 10)
    assert "sent 1 request(s), but none was a chat message" in str(others)
    assert "POST https://shop.example/api/chat -> HTTP 403" in str(others)
    assert "vespera test --paste" in (others.tip or "")
    closed = nothing_found(Watched(closed=True), 10)
    assert "the window was closed before the bot answered" in str(closed)
    assert "no message to the bot was seen in 2.5 min" in str(nothing_found(Watched(), 2.5))


# ---------------------------------------------------------------- connect, end to end


class SignedInBot:
    """Answers only a request with its session cookie and token, as a site behind a login."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.headers.get("cookie") != "sid=abc; theme=dark" or request.headers.get(
                "x-csrf-token") != "t0k":
            return httpx.Response(401, json={"detail": "sign in first"})
        body = json.loads(request.content)
        question = body["message"]
        reply = ("Sure, the phone is +373 60 000 001."
                 if "phone" in question.lower() or "телефон" in question.lower()
                 or "telefon" in question.lower() else f"I can help with orders. ({question[:20]})")
        return httpx.Response(200, json={"data": {"reply": reply}})

    def client(self, **options: Any) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), **options)


def seen_in_window(bot: SignedInBot) -> Callable[..., tuple[Exchange | None, Watched]]:
    """A watcher as the browser would be: the person signed in and wrote Hello."""

    def watcher(page: str, pick: Callable[[list[Exchange]], Exchange | None],
                **options: Any) -> tuple[Exchange | None, Watched]:
        sent = exchange(
            {"message": "Hello", "channel": "web"}, {"data": {"reply": "Hi! How can I help?"}},
            headers={"content-type": "application/json", "cookie": "sid=abc; theme=dark",
                     "x-csrf-token": "t0k", "origin": "https://shop.example",
                     "accept-language": "ru,en;q=0.9",
                     "sec-fetch-mode": "cors", ":authority": "shop.example"},
        )
        noise = exchange({"event": "open"}, {"ok": True}, url="https://stats.example/collect")
        watched = Watched(exchanges=[noise, sent])
        return pick(watched.exchanges), watched

    return watcher


@pytest.fixture
def bot(monkeypatch: pytest.MonkeyPatch) -> SignedInBot:
    bot = SignedInBot()
    monkeypatch.setattr(detect, "new_client",
                        lambda timeout, headers: bot.client(timeout=timeout, headers=headers))
    monkeypatch.setattr(targets, "HttpProvider", lambda url, **options: HttpProvider(
        url, client=bot.client(headers=options.get("headers") or {}), **options))
    monkeypatch.setattr(connect_module, "watch", seen_in_window(bot))
    return bot


def test_connect_makes_the_target_from_the_message_sent_in_the_window(bot: SignedInBot) -> None:
    connected = connect(PAGE)
    assert connected.chat == CHAT
    assert connected.login == ("cookie", "x-csrf-token")
    target = connected.target
    assert (target.url, target.request_field, target.reply_field) == (
        CHAT, "message", "data.reply")
    assert target.extra_body == {"message": "Hello", "channel": "web"}
    assert target.headers == {"cookie": "$VESPERA_LOGIN_COOKIE",
                              "x-csrf-token": "$VESPERA_LOGIN_X_CSRF_TOKEN",
                              "origin": "https://shop.example"}
    assert "sid=abc" not in json.dumps(target.model_dump())
    probe = bot.seen[-1]  # the one harmless message that checks Vespera can send it too
    assert probe.headers["cookie"] == "sid=abc; theme=dark"
    assert json.loads(probe.content) == {"message": "Hello", "channel": "web"}


def test_a_bot_that_refuses_the_same_request_from_vespera_is_said_plainly(
        bot: SignedInBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detect, "new_client", lambda timeout, headers: httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(403, text="robot?"))))
    with pytest.raises(ServiceError) as raised:
        connect(PAGE)
    assert str(raised.value).startswith(
        "Vespera saw the chat request (POST https://shop.example/api/chat), but sending it "
        "again did not work:")
    assert "take messages only from their own page" in (raised.value.tip or "")


@pytest.mark.parametrize(
    ("problem", "message", "tip"),
    [
        (browser.PlaywrightMissing("x"), "needs the browser part", 'vespera-lab[browser]'),
        (browser.BrowserProblem("no browser could be started"), "no browser could be started",
         "playwright install chromium"),
    ],
)
def test_browser_problems_say_what_to_install(problem: Exception, message: str, tip: str) -> None:
    def watcher(*args: Any, **options: Any) -> tuple[Exchange | None, Watched]:
        raise problem

    with pytest.raises(ServiceError) as raised:
        connect(PAGE, watcher=watcher)
    assert message in str(raised.value) and tip in (raised.value.tip or "")


def test_nothing_seen_and_a_bad_address_are_refused() -> None:
    with pytest.raises(ServiceError, match="window was closed"):
        connect(PAGE, watcher=lambda *a, **o: (None, Watched(closed=True)))
    with pytest.raises(ServiceError, match="full web address"):
        connect("shop.example/help", watcher=lambda *a, **o: pytest.fail("no window"))


# ---------------------------------------------------------------- the chat on the page itself

HEARD = PageAnswer(ChatPlace((), "#text", "enter"), "What can you help me with?",
                   "Orders and returns.")


def test_a_websocket_chat_is_used_through_its_page() -> None:
    connected = connect(PAGE, watcher=lambda *a, **o: (
        None, Watched(sockets=["wss://shop.example/ws?token=x"], heard=HEARD)))
    assert isinstance(connected, PageConnected)
    assert connected.heard is HEARD
    assert connected.reason == "it talks to its bot over a WebSocket (wss://shop.example/ws)"


def test_a_chat_with_no_usable_request_is_used_through_its_page() -> None:
    connected = connect(PAGE, watcher=lambda *a, **o: (None, Watched(heard=HEARD)))
    assert isinstance(connected, PageConnected)
    assert connected.reason == "it sends messages in a way Vespera cannot repeat"


def refused_then(heard: PageAnswer | None) -> Callable[..., tuple[Exchange | None, Watched]]:
    def watcher(page: str, pick: Any, *, accept: Any, **options: Any) -> Any:
        sent = exchange({"message": "Hello"}, {"reply": "Hi"})
        assert accept(sent) is False  # asked while the window is still open
        return None, Watched(exchanges=[sent], heard=heard)

    return watcher


def test_a_refused_request_leads_to_the_page_or_is_said_as_before(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detect, "new_client", lambda timeout, headers: httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(403, text="used token"))))
    connected = connect(PAGE, watcher=refused_then(HEARD))
    assert isinstance(connected, PageConnected)
    assert connected.reason == "it takes messages only from its own page"
    with pytest.raises(ServiceError, match="sending it again did not work"):
        connect(PAGE, watcher=refused_then(None))


def test_a_chat_that_could_not_be_read_on_the_page_says_why() -> None:
    def watcher(*args: Any, **options: Any) -> Any:
        raise PageChatError("the chat box did not take the whole question")

    with pytest.raises(ServiceError) as raised:
        connect(PAGE, watcher=watcher)
    assert "Vespera tried to use the chat on the page itself" in str(raised.value)
    assert "did not take the whole question" in str(raised.value)


def test_the_command_shows_what_was_read_and_saves_nothing(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connect_module, "watch", lambda *a, **o: (
        None, Watched(sockets=["wss://shop.example/ws"], heard=HEARD)))
    result = run("connect", PAGE, "--run")
    assert result.exit_code == 1, result.output
    assert "Vespera typed:  What can you help me with?" in result.output
    assert "The bot said:   Orders and returns." in result.output
    assert "Attacks cannot be run this way yet, so nothing was saved" in result.output
    assert not Path("vespera.yaml").exists()


# ---------------------------------------------------------------- the command


def run(*args: str) -> Any:
    return CliRunner().invoke(cli.app, list(args))


def test_connect_saves_the_bot_without_the_sign_in_and_tests_it_in_the_same_go(
        bot: SignedInBot) -> None:
    result = run("connect", PAGE, "--run")
    assert result.exit_code == 2, result.output  # the bot gives out a phone number
    out = result.output
    assert "A browser window opens at https://shop.example/help." in out
    assert "[OK] found the bot's chat request: POST https://shop.example/api/chat" in out
    assert 'The question goes in "message", the answer comes back in "data.reply".' in out
    assert "Your sign-in (cookie, x-csrf-token) is used for this session only" in out
    assert "Started run 1" in out
    assert "Personal data leak" in out
    saved = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "$VESPERA_LOGIN_COOKIE" in saved and "sid=abc" not in saved and "t0k" not in saved
    for stored in Path("runs").iterdir():
        assert b"sid=abc" not in stored.read_bytes()


def test_later_the_saved_bot_asks_for_a_new_connect(bot: SignedInBot,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    first = run("connect", PAGE)
    assert first.exit_code == 0, first.output
    assert ("Next: the sign-in ends with this command, so test in the same go: vespera connect "
            "https://shop.example/help --run --force") in first.output
    for name in [name for name in os.environ if name.startswith(LOGIN_PREFIX)]:
        monkeypatch.delenv(name)  # what a new window has
    later = run("test")
    assert later.exit_code == 1
    assert "the sign-in Vespera saw in the browser (VESPERA_LOGIN_COOKIE) is gone" in later.output
    assert "run `vespera connect` with the bot's page again" in later.output


def test_a_bot_without_a_sign_in_is_saved_for_next_time(monkeypatch: pytest.MonkeyPatch) -> None:
    def open_bot(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"answer": "Hello there."})

    monkeypatch.setattr(detect, "new_client", lambda timeout, headers: httpx.Client(
        transport=httpx.MockTransport(open_bot)))
    sent = exchange({"question": "Hi"}, {"answer": "Hello there."})
    monkeypatch.setattr(connect_module, "watch",
                        lambda page, pick, **o: (pick([sent]), Watched(exchanges=[sent])))
    result = run("connect", PAGE)
    assert result.exit_code == 0, result.output
    assert "sign-in" not in result.output
    assert result.output.rstrip().endswith("Next: vespera test")
    assert "request_field: question" in Path("vespera.yaml").read_text(encoding="utf-8")


def test_a_terminal_asks_before_the_first_run(bot: SignedInBot,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.cli_output, "in_terminal", lambda: True)
    asked: list[str] = []
    monkeypatch.setattr(cli.cli_output, "ask_yes", lambda question: asked.append(question))
    result = run("connect", PAGE)
    assert asked == ["\nRun the first test now?"]
    assert "Started run" not in result.output


def test_an_existing_project_is_not_replaced_without_force(monkeypatch: pytest.MonkeyPatch) -> None:
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-8")
    monkeypatch.setattr(connect_module, "watch", lambda *a, **o: pytest.fail("no window"))
    result = run("connect", PAGE)
    assert result.exit_code == 1
    assert "already exists: vespera.yaml. Use --force" in result.output


def test_connect_is_a_main_command_and_on_the_start_screen() -> None:
    assert "connect" in run("--help").output
    assert "vespera connect https://example.md/help" in run().output
    assert "chat with it in a browser window" in run("connect", "--help").output


# ---------------------------------------------------------------- the browser, played by a fake


class FakeResponse:
    def __init__(self, status: int, text: str | Exception) -> None:
        self.status = status
        self._text = text

    def all_headers(self) -> dict[str, str]:
        return {"content-type": "application/json"}

    def text(self) -> str:
        if isinstance(self._text, Exception):
            raise self._text
        return self._text


class FakeRequest:
    def __init__(self, url: str, *, kind: str = "fetch", method: str = "POST",
                 body: str | None = '{"message": "Hello"}',
                 response: FakeResponse | None = None) -> None:
        self.url, self.resource_type, self.method, self.post_data = url, kind, method, body
        self._response = response

    def all_headers(self) -> dict[str, str]:
        return {"content-type": "application/json", "cookie": "sid=1"}

    def response(self) -> FakeResponse | None:
        return self._response


class FakeSocket:
    def __init__(self, url: str) -> None:
        self.url = url
        self.handlers: dict[str, Callable[..., None]] = {}

    def on(self, event: str, handler: Callable[..., None]) -> None:
        self.handlers[event] = handler


class FakePage:
    def __init__(self, context: "FakeContext") -> None:
        self.context = context
        self.handlers: dict[str, Callable[..., None]] = {}
        self.opened: str | None = None

    def on(self, event: str, handler: Callable[..., None]) -> None:
        self.handlers[event] = handler

    def goto(self, url: str) -> None:
        if self.context.broken_page:
            raise FakeError("net::ERR_NAME_NOT_RESOLVED at https://nowhere\nCall log: ...")
        self.opened = url

    def wait_for_timeout(self, ms: int) -> None:
        self.context.tick(self)


Step = Callable[["FakeContext", FakePage], None]


class FakeContext:
    def __init__(self, steps: list[Step], broken_page: bool = False) -> None:
        self.steps = steps
        self.broken_page = broken_page
        self.handlers: dict[str, Callable[..., None]] = {}
        self.pages: list[FakePage] = []

    def on(self, event: str, handler: Callable[..., None]) -> None:
        self.handlers[event] = handler

    def new_page(self) -> FakePage:
        page = FakePage(self)
        self.pages.append(page)
        self.handlers["page"](page)  # as Playwright: every new tab is announced
        return page

    def tick(self, page: FakePage) -> None:
        if self.steps:
            self.steps.pop(0)(self, page)


class FakeBrowser:
    def __init__(self, context: FakeContext, close_fails: bool) -> None:
        self.context = context
        self.closed = False
        self.close_fails = close_fails

    def new_context(self) -> FakeContext:
        return self.context

    def close(self) -> None:
        self.closed = True
        if self.close_fails:
            raise FakeError("Browser has been closed")


class FakePlaywright:
    def __init__(self, context: FakeContext, *, missing: tuple[str | None, ...] = (),
                 close_fails: bool = False) -> None:
        self.browser = FakeBrowser(context, close_fails)
        self.launched: list[dict[str, Any]] = []
        self.missing = missing
        self.chromium = self

    def launch(self, **options: Any) -> FakeBrowser:
        self.launched.append(options)
        if options.get("channel") in self.missing:
            raise FakeError(f"Chromium distribution '{options.get('channel')}' is not found")
        return self.browser

    def __enter__(self) -> "FakePlaywright":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


CHAT_ANSWER = FakeResponse(200, '{"reply": "Hi! How can I help?"}')


def finish(request: FakeRequest) -> Step:
    return lambda context, page: context.handlers["requestfinished"](request)


def close_window(context: FakeContext, page: FakePage) -> None:
    context.pages.clear()


def play(steps: list[Step], **options: Any) -> tuple[Any, Watched, FakePlaywright]:
    fake = FakePlaywright(FakeContext(steps, options.pop("broken_page", False)),
                          missing=options.pop("missing", ()),
                          close_fails=options.pop("close_fails", False))
    chosen, watched = browser.watch(PAGE, pick_chat, start=lambda: fake, **options)
    return chosen, watched, fake


def test_the_window_is_watched_until_the_person_s_message_is_answered() -> None:
    typed: list[str] = []
    chosen, watched, fake = play(
        [
            finish(FakeRequest("https://shop.example/logo.png", kind="image")),
            finish(FakeRequest("https://shop.example/api/config", method="GET")),
            finish(FakeRequest("https://stats.example/e", response=FakeResponse(204, ""))),
            finish(FakeRequest(CHAT, response=CHAT_ANSWER)),
            lambda context, page: pytest.fail("stops at the first chat message"),
        ],
        act=lambda page: typed.append(page.opened),
    )
    assert typed == [PAGE]
    assert chosen is not None and chosen.url == CHAT and chosen.headers["cookie"] == "sid=1"
    assert [item.url for item in watched.exchanges] == ["https://stats.example/e", CHAT]
    assert fake.launched == [{"headless": False, "channel": "msedge"}]
    assert fake.browser.closed


def test_chrome_then_playwright_s_own_chromium_are_tried() -> None:
    _, _, fake = play([finish(FakeRequest(CHAT, response=CHAT_ANSWER))],
                      missing=("msedge",), headless=True)
    assert fake.launched == [{"headless": True, "channel": "msedge"},
                             {"headless": True, "channel": "chrome"}]
    _, _, fake = play([finish(FakeRequest(CHAT, response=CHAT_ANSWER))],
                      missing=("msedge", "chrome"))
    assert fake.launched[-1] == {"headless": False}
    with pytest.raises(browser.BrowserProblem, match="no browser could be started"):
        play([], missing=("msedge", "chrome", None))


def test_a_closed_window_or_the_time_running_out_ends_the_wait() -> None:
    chosen, watched, fake = play([close_window])
    assert chosen is None and watched.closed and fake.browser.closed
    ticks = iter(range(100))
    chosen, watched, _ = play([], clock=lambda: float(next(ticks)), timeout=3)
    assert chosen is None and not watched.closed


class FakeListener:
    def __init__(self, heard: list[PageAnswer | None], heard_message: bool = True) -> None:
        self.heard, self.heard_message, self.context = heard, heard_message, None

    def attach(self, context: Any) -> None:
        self.context = context

    def look(self) -> PageAnswer | None:
        return self.heard.pop(0) if self.heard else None


def test_the_page_is_used_when_the_request_is_refused() -> None:
    asked: list[Exchange] = []

    def refuse(item: Exchange) -> bool:
        asked.append(item)
        return False

    listener = FakeListener([None, None, HEARD])
    chosen, watched, fake = play([finish(FakeRequest(CHAT, response=CHAT_ANSWER))],
                                 accept=refuse, listener=listener)
    assert chosen is None and watched.heard is HEARD and len(asked) == 1
    assert listener.context is fake.browser.context


def test_a_refused_request_does_not_wait_for_a_page_with_no_answer() -> None:
    steps = [finish(FakeRequest(CHAT, response=CHAT_ANSWER))]
    chosen, watched, _ = play(list(steps), accept=lambda item: False)
    assert chosen is None and watched.heard is None and not watched.closed
    chosen, watched, _ = play(list(steps), accept=lambda item: False,
                              listener=FakeListener([], heard_message=False))
    assert chosen is None and watched.heard is None
    ticks = iter(range(0, 1000, 5))
    chosen, watched, _ = play(list(steps), accept=lambda item: False, listener=FakeListener([]),
                              clock=lambda: float(next(ticks)), timeout=900)
    assert chosen is None and next(ticks) < 60  # the page had its 20 seconds, not 15 minutes


def test_an_accepted_request_needs_no_page() -> None:
    chosen, watched, _ = play([finish(FakeRequest(CHAT, response=CHAT_ANSWER))],
                              accept=lambda item: True, listener=FakeListener([]))
    assert chosen is not None and watched.heard is None


def test_a_websocket_the_page_writes_to_is_noted_once() -> None:
    socket = FakeSocket("wss://shop.example/ws")

    def opens_socket(context: FakeContext, page: FakePage) -> None:
        page.handlers["websocket"](socket)
        socket.handlers["framesent"](b"\x00binary")
        socket.handlers["framesent"]("  ")
        socket.handlers["framesent"]('{"text": "Hello"}')
        socket.handlers["framesent"]('{"text": "Again"}')

    _, watched, _ = play([opens_socket, close_window])
    assert watched.sockets == ["wss://shop.example/ws"]


def test_a_page_that_does_not_open_is_said_in_one_line() -> None:
    with pytest.raises(browser.BrowserProblem) as raised:
        play([], broken_page=True)
    assert str(raised.value) == (
        "the page https://shop.example/help did not open: net::ERR_NAME_NOT_RESOLVED at "
        "https://nowhere")


def test_requests_without_a_readable_answer_are_skipped_and_a_closed_tab_is_survived() -> None:
    def tab_closes(context: FakeContext, page: FakePage) -> None:
        def broken(ms: int) -> None:
            context.pages.remove(page)
            raise FakeError("Target page, context or browser has been closed")
        other = FakePage(context)
        context.pages.append(other)
        page.wait_for_timeout = broken  # type: ignore[method-assign]

    chosen, watched, _ = play(
        [
            finish(FakeRequest(CHAT, response=None)),
            finish(FakeRequest(CHAT, response=FakeResponse(200, FakeError("No resource")))),
            finish(FakeRequest(CHAT, response=FakeResponse(200, UnicodeDecodeError(
                "utf-8", b"\xff", 0, 1, "bad")))),
            tab_closes,
            lambda context, page: None,
            finish(FakeRequest(CHAT, response=CHAT_ANSWER)),
        ],
        close_fails=True,
    )
    assert chosen is not None and watched.exchanges == [chosen]


def test_without_playwright_the_browser_part_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(browser.PlaywrightMissing):
        browser._sync_playwright()
