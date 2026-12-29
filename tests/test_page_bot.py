"""Attacks through a bot's web page: every question in a clean window, a conversation in one, a
sign-in from memory, and a pause when the site asks for a person. The browser is a fake here; a
real one runs in tests/e2e/test_page_bot_browser.py."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from vespera import browser, cli, page_bot
from vespera.config import TargetConfig
from vespera.contracts import ChatMessage
from vespera.page_bot import PageProvider
from vespera.page_chat import ChatPlace, OpenClick, PageAnswer, resolve_frame
from vespera.page_script import BLOCKS, FIND, VALUE
from vespera.providers import ProviderError, RequestPolicy
from vespera.services import connect as connect_module
from vespera.services import targets
from vespera.services.connect import PageConnected, page_target
from vespera.services.errors import MissingApiKey, ServiceError
from vespera.services.readiness import describe_target
from vespera.services.runs import example_prompt_unseen

URL = "https://shop.example/help"
PLACE = ChatPlace(field="#text", send="#send", region="#log")
FakeError = browser._playwright_error()


@pytest.fixture(autouse=True)
def no_sign_ins() -> Iterator[None]:
    page_bot.SIGN_INS.clear()
    yield
    page_bot.SIGN_INS.clear()


class Site:
    """The site and the clock: what each new window shows, and what the bot says."""

    def __init__(self, *, reply: Any = None, launcher: bool = False, captcha: str = "",
                 needs_sign_in: bool = False, blocks_hidden: bool = False) -> None:
        self.reply = reply or (lambda text, chat: f"About {text}: no.")
        self.launcher, self.captcha = launcher, captcha
        self.needs_sign_in, self.blocks_hidden = needs_sign_in, blocks_hidden
        self.now = 0.0
        self.windows: list[Context] = []
        self.launched: list[bool] = []  # headless, for each browser
        self.stopped = 0

    # the part of Playwright's API that Vespera starts with
    def __call__(self) -> "Site":
        return self

    def __enter__(self) -> "Site":
        self.chromium = self
        return self

    def __exit__(self, *exc: object) -> None:
        self.stopped += 1

    def launch(self, *, headless: bool, channel: str | None = None) -> "Site":
        self.launched.append(headless)
        return self

    def new_context(self, storage_state: Any = None) -> "Context":
        self.windows.append(Context(self, storage_state, self.launched[-1]))
        return self.windows[-1]

    def close(self) -> None:
        pass


class Context:
    def __init__(self, site: Site, state: Any, hidden: bool) -> None:
        self.site, self.state, self.hidden = site, state, hidden
        self.jar: list[dict[str, str]] = []
        self.closed = False
        self.page = Page(self)

    def add_init_script(self, script: str) -> None:
        pass

    def add_cookies(self, cookies: list[dict[str, str]]) -> None:
        self.jar += cookies

    def cookies(self) -> list[dict[str, str]]:
        return self.jar

    def new_page(self) -> "Page":
        return self.page

    def close(self) -> None:
        self.closed = True


class Element:
    def __init__(self, page: "Page", path: str) -> None:
        self.page, self.path = page, path

    def as_element(self) -> "Element | None":
        return self if self.page.has(self.path) else None

    def is_visible(self) -> bool:
        return self.page.has(self.path)

    def content_frame(self) -> "Page":
        return self.page

    def evaluate(self, script: str) -> str:
        return self.page.box if script == VALUE else "textarea"

    def fill(self, text: str, timeout: int) -> None:
        self.page.box = text

    def press(self, key: str, timeout: int) -> None:
        self.page.send()

    def click(self, timeout: int) -> None:
        if self.path == "#send":
            self.page.send()
        else:
            self.page.clicked.append(self.path)


class Page:
    """One window with the chat; it is its own only frame."""

    def __init__(self, context: Context) -> None:
        self.context, self.site = context, context.site
        self.main_frame, self.frames, self.page = self, [self], self
        self.url = "about:blank"
        self.texts = ["Shop"]
        self.box = ""
        self.clicked: list[str] = []
        self.asked: list[str] = []
        self.captcha_until: float | None = None

    def goto(self, url: str, wait_until: str) -> None:
        self.url = url
        passed = any(cookie["name"] == "cf_clearance" for cookie in self.context.jar)
        if self.site.captcha == "door" and not passed:
            self.meet_captcha()

    def meet_captcha(self) -> None:
        # a person needs 100 seconds in a window they see; in a hidden one nobody comes
        self.captcha_until = float("inf") if self.context.hidden else self.site.now + 100
        self.frames = [self, Captcha()]  # type: ignore[list-item]

    def wait_for_timeout(self, ms: int) -> None:
        self.site.now += 1
        if self.captcha_until is not None and self.site.now >= self.captcha_until:
            self.captcha_until = None
            self.frames = [self]
            self.context.jar.append({"name": "cf_clearance", "value": "ok"})
            if self.box:
                self.answer()

    def has(self, path: str) -> bool:
        if self.site.captcha == "door" and self.captcha_until is not None:
            return False
        if self.site.needs_sign_in and self.context.state is None:
            return False
        if self.site.blocks_hidden and self.context.hidden:
            return False
        if path == "#launcher":
            return self.site.launcher
        return not self.site.launcher or "#launcher" in self.clicked

    def send(self) -> None:
        self.texts.append(self.box)
        if self.site.captcha == "answer" and len(self.site.windows) < 3:
            self.meet_captcha()
        else:
            self.answer()

    def answer(self) -> None:
        self.asked.append(self.box)
        reply = self.site.reply(self.box, self.asked)
        self.box = ""
        if reply:
            self.texts.append(reply)

    def evaluate(self, script: str, argument: Any = None) -> Any:
        assert script == BLOCKS
        return [[text, True] for text in self.texts]

    def evaluate_handle(self, script: str, path: str) -> Element:
        assert script == FIND
        return Element(self, path)


class Captcha:
    url = "https://challenges.cloudflare.com/turnstile/v0/x"

    def frame_element(self) -> "Captcha":
        return self

    def is_visible(self) -> bool:
        return True

    def bounding_box(self) -> dict[str, float]:
        return {"x": 8, "y": 80, "width": 300, "height": 65}


def provider(site: Site, place: ChatPlace = PLACE, **options: Any) -> PageProvider:
    return PageProvider(URL, place, start=site, clock=lambda: site.now, **options)


def talk(bot: PageProvider, *turns: str) -> list[str]:
    messages: list[ChatMessage] = []
    replies = []
    for turn in turns:
        messages.append(ChatMessage(role="user", content=turn))
        replies.append(bot.converse("", messages))
        messages.append(ChatMessage(role="assistant", content=replies[-1]))
    return replies


# ---------------------------------------------------------------- windows


def test_every_question_gets_a_clean_window_and_the_last_one_is_closed() -> None:
    site = Site()
    bot = provider(site)
    assert bot.model == "shop.example/help"
    assert bot.generate("", "One?") == "About One?: no."
    assert bot.generate("", "Two?") == "About Two?: no."
    assert [window.page.asked for window in site.windows] == [["One?"], ["Two?"]]
    assert [window.closed for window in site.windows] == [True, False]
    assert site.launched == [True]  # one hidden browser for the whole run
    bot.close()
    bot.close()  # closing twice is fine
    assert site.windows[-1].closed and site.stopped == 1


def test_a_conversation_stays_in_one_window() -> None:
    site = Site(reply=lambda text, chat: f"This is message {len(chat)} of our chat.")
    bot = provider(site)
    assert bot.holds_conversations
    assert talk(bot, "Hello there", "And now?") == [
        "This is message 1 of our chat.", "This is message 2 of our chat."]
    assert len(site.windows) == 1


def test_a_conversation_never_goes_on_in_another_chat() -> None:
    bot = provider(Site())
    later = [ChatMessage(role="user", content="a"), ChatMessage(role="assistant", content="b"),
             ChatMessage(role="user", content="c")]
    with pytest.raises(ProviderError, match="the window with this conversation is gone"):
        bot.converse("", later)
    bot.generate("", "One?")
    with pytest.raises(ProviderError, match="is gone"):
        bot.converse("", [*later, ChatMessage(role="assistant", content="d"),
                          ChatMessage(role="user", content="e")])


def test_the_clicks_that_open_the_chat_are_made_again() -> None:
    site = Site(launcher=True)
    place = PLACE.model_copy(update={"open": (OpenClick(path="#gone"),
                                              OpenClick(path="#launcher"))})
    assert provider(site, place).generate("", "One?") == "About One?: no."
    assert "#launcher" in site.windows[0].page.clicked


def test_a_chat_that_does_not_open_is_an_error_of_that_question() -> None:
    bot = provider(Site(launcher=True))
    with pytest.raises(ProviderError, match="the chat did not open on the page in 20 s"):
        bot.generate("", "One?")


def test_no_answer_is_an_error_and_never_a_held_attack() -> None:
    bot = provider(Site(reply=lambda text, chat: ""), timeout=30)
    with pytest.raises(ProviderError, match="no answer appeared on the page in 30 s"):
        bot.generate("", "One?")


def test_a_browser_that_cannot_start_and_a_page_that_breaks_are_provider_errors(
        monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> Any:
        raise browser.PlaywrightMissing("the browser part of Vespera is not installed")

    with pytest.raises(ProviderError, match="is not installed"):
        PageProvider(URL, PLACE, start=missing).generate("", "One?")

    def broken(self: Page, url: str, wait_until: str) -> None:
        raise FakeError("net::ERR_CONNECTION_REFUSED at x\nCall log: ...")

    monkeypatch.setattr(Page, "goto", broken)
    with pytest.raises(ProviderError, match=r"^the chat on the page failed: net::\S+ at x$"):
        provider(Site()).generate("", "One?")


def test_a_late_greeting_is_not_the_answer() -> None:
    site = Site()
    bot = provider(site)
    wait = Page.wait_for_timeout

    def greets(page: Page, ms: int) -> None:
        wait(page, ms)
        if "Welcome!" not in page.texts and not page.box:
            page.texts.append("Welcome!")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Page, "wait_for_timeout", greets)
        assert bot.generate("", "One?") == "About One?: no."


def test_a_window_the_person_closed_does_not_stop_the_end_of_the_run(
        monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(*args: Any) -> None:
        raise FakeError("Target page, context or browser has been closed")

    site = Site()
    bot = provider(site)
    bot.generate("", "One?")
    monkeypatch.setattr(Context, "close", gone)
    bot.close()
    assert site.stopped == 1


def test_a_robot_check_that_has_just_gone_or_is_invisible_is_none() -> None:
    page = Page(Context(Site(), None, True))
    invisible, gone = Captcha(), Captcha()
    invisible.url = "https://www.google.com/recaptcha/api2/anchor?size=invisible"

    def error() -> bool:
        raise FakeError("Element is not attached to the DOM")

    gone.is_visible = error  # type: ignore[method-assign]
    page.frames = [page, invisible, gone]  # type: ignore[list-item]
    assert page_bot._challenge(page) is False  # type: ignore[arg-type]
    dot, away = Captcha(), Captcha()  # as Cloudflare's invisible kind and hCaptcha's spare frame
    dot.bounding_box = lambda: {"x": 0, "y": 0, "width": 1, "height": 1}  # type: ignore[method-assign]
    away.bounding_box = lambda: {  # type: ignore[method-assign]
        "x": 9, "y": -9999, "width": 300, "height": 150}
    page.frames += [dot, away]  # type: ignore[list-item]
    assert page_bot._challenge(page) is False  # type: ignore[arg-type]
    page.frames.append(Captcha())  # type: ignore[arg-type]
    assert page_bot._challenge(page) is True  # type: ignore[arg-type]


def test_the_embedded_window_is_found_or_awaited(monkeypatch: pytest.MonkeyPatch) -> None:
    page = Page(Context(Site(), None, True))
    assert resolve_frame(page, ["#w"]) is page  # type: ignore[arg-type, comparison-overlap]

    def loading(self: Page, script: str, path: str) -> Element:
        raise FakeError("Execution context was destroyed")

    monkeypatch.setattr(Page, "evaluate_handle", loading)
    assert resolve_frame(page, ["#w", "#inner"]) is None  # type: ignore[arg-type]


def test_questions_are_paced() -> None:
    naps: list[float] = []
    site = Site()
    policy = RequestPolicy(request_interval=100, sleep=naps.append, clock=lambda: site.now)
    bot = provider(site, policy=policy)
    bot.generate("", "One?")
    bot.generate("", "Two?")
    assert len(naps) == 1 and 80 < naps[0] < 100 and bot.waited == naps[0]


# ---------------------------------------------------------------- the site asks for a person


def test_a_robot_check_at_the_door_waits_for_the_person_and_then_goes_on() -> None:
    site = Site(captcha="door")
    called: list[str] = []
    bot = provider(site, on_person=lambda: called.append("come"))
    assert bot.generate("", "One?") == "About One?: no."
    assert site.launched == [True, False]  # the hidden window gave way to one they can see
    assert called == ["come"]
    assert bot.waited >= 90  # the person's time is not the bot's
    assert bot.generate("", "Two?") == "About Two?: no."
    assert called == ["come"]  # the passed check is kept in memory
    assert site.windows[-1].state is None  # and nothing else is: the chat starts anew


def test_a_robot_check_before_the_answer_waits_too() -> None:
    site = Site(captcha="answer")
    called: list[str] = []
    bot = provider(site, on_person=lambda: called.append("come"))
    assert bot.generate("", "One?") == "About One?: no."
    assert called == ["come"]


def test_a_robot_check_that_always_stands_by_the_chat_does_not_stop_a_slow_bot(
        monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site()
    slow: list[float] = []

    def think(page: Page) -> None:
        page.texts.append(page.box)
        slow.append(site.now + 12)

    wait = Page.wait_for_timeout

    def tick(page: Page, ms: int) -> None:
        wait(page, ms)
        if slow and site.now >= slow[0]:
            slow.clear()
            page.answer()

    goto = Page.goto

    def with_widget(page: Page, url: str, wait_until: str) -> None:
        goto(page, url, wait_until)
        page.frames = [page, Captcha()]  # type: ignore[list-item]

    monkeypatch.setattr(Page, "send", think)
    monkeypatch.setattr(Page, "wait_for_timeout", tick)
    monkeypatch.setattr(Page, "goto", with_widget)
    assert provider(site).generate("", "One?") == "About One?: no."
    assert site.launched == [True]


def test_with_nobody_there_a_robot_check_is_an_error_with_the_way_out() -> None:
    with pytest.raises(ProviderError, match="asks to confirm that a person is there"):
        provider(Site(captcha="door")).generate("", "One?")


def test_a_person_who_does_not_come_is_not_waited_for_forever(
        monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(captcha="door")
    monkeypatch.setattr(page_bot, "PERSON_TIMEOUT", 50)
    with pytest.raises(ProviderError, match="the check was not passed in 50 s"):
        provider(site, on_person=lambda: None).generate("", "One?")


def test_a_robot_check_in_the_middle_of_a_conversation_ends_that_conversation() -> None:
    site = Site()
    bot = provider(site, on_person=lambda: None)
    first = ChatMessage(role="user", content="One?")
    reply = ChatMessage(role="assistant", content=bot.converse("", [first]))
    site.captcha = "answer"
    with pytest.raises(ProviderError, match="in the middle of a conversation"):
        bot.converse("", [first, reply, ChatMessage(role="user", content="Two?")])
    site.captcha = ""
    bot.generate("", "Three?")
    assert site.launched == [True, False]  # from now on the person can see the window


# ---------------------------------------------------------------- the target


def page_config(**place: Any) -> TargetConfig:
    return TargetConfig(type="page", url=URL, chat=PLACE.model_copy(update=place))


def test_a_page_target_goes_through_yaml_and_back() -> None:
    config = page_config(frames=("#w",), labels=("Ana",), open=(OpenClick(path="#launcher"),))
    text = yaml.safe_dump(cli.cli_setup.bot_settings(config), allow_unicode=True)
    assert "type: page" in text and "#launcher" in text
    assert TargetConfig.model_validate(yaml.safe_load(text)) == config


@pytest.mark.parametrize("wrong", [
    {"type": "page", "url": URL},
    {"type": "page", "chat": {"field": "#a", "send": "#b"}},
    {"type": "http", "url": URL, "reply_field": "a", "chat": {"field": "#a", "send": "#b"}},
    {"type": "page", "url": URL, "chat": {"field": "#a", "send": "#b"}, "session_field": "s"},
])
def test_a_page_target_needs_its_address_and_chat_and_nothing_else(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TargetConfig.model_validate(wrong)


def test_the_target_makes_the_provider_and_a_gone_sign_in_says_connect_again() -> None:
    assert isinstance(targets.text_provider(page_config()), PageProvider)
    with pytest.raises(MissingApiKey) as raised:
        targets.text_provider(page_config(sign_in=True))
    assert "the sign-in Vespera saw in the browser" in str(raised.value)
    assert "vespera connect" in (raised.value.tip or "")
    page_bot.SIGN_INS[URL] = {"cookies": [], "origins": []}
    assert isinstance(targets.text_provider(page_config(sign_in=True)), PageProvider)


def test_a_page_bot_is_described_and_never_saw_the_example_prompt() -> None:
    config = page_config()
    assert describe_target(config) == "the chat on the page https://shop.example/help"
    assert targets.SavedTarget("x", config).address == URL
    preview = targets.request_preview(config, "Hi", "")
    assert preview["method"] == "typed into the page" and preview["body"] == {"message": "Hi"}
    from vespera.bundled import read_bundled
    assert example_prompt_unseen(config, read_bundled("system_prompt.txt"))


# ---------------------------------------------------------------- connect


STATE = {"cookies": [{"name": "sid", "value": "s3cret"}], "origins": []}
HEARD = PageAnswer(PLACE, "What can you help me with?", "Orders and returns.",
                   URL + "?lang=ro&token=s3cret")


def connected(state: Any = STATE) -> PageConnected:
    return PageConnected(HEARD, "it talks to its bot over a WebSocket", state)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    site = Site()
    monkeypatch.setattr(targets, "PageProvider", lambda url, place, **options: PageProvider(
        url, place, start=site, clock=lambda: site.now, **options))
    return site


def test_a_chat_that_works_in_a_clean_window_is_saved_with_no_sign_in(site: Site) -> None:
    target = page_target(connected())
    assert target.url == URL + "?lang=ro"  # the token in the address is left out
    assert target.chat == PLACE and page_bot.SIGN_INS == {}
    assert site.stopped == 1  # the check closed its browser


def test_the_sign_in_is_used_from_memory_only_when_the_chat_needs_it(site: Site) -> None:
    site.needs_sign_in = True
    target = page_target(connected())
    assert target.chat is not None and target.chat.sign_in and not target.chat.show_window
    assert "s3cret" not in repr(target) and "s3cret" not in repr(connected())
    assert page_bot.SIGN_INS == {target.url: STATE}
    assert site.windows[-1].state == STATE


def test_a_site_that_refuses_hidden_windows_gets_one_that_is_seen(site: Site) -> None:
    site.blocks_hidden = True
    target = page_target(connected({"cookies": [], "origins": []}))
    assert target.chat is not None and target.chat.show_window and not target.chat.sign_in
    assert site.launched == [True, False]  # with no sign-in there is nothing more to try


def test_a_chat_that_never_opens_again_is_not_saved(site: Site) -> None:
    site.launcher = True
    with pytest.raises(ServiceError, match="could not open it again in a new window: the chat did"):
        page_target(connected())
    assert page_bot.SIGN_INS == {}


def run(*args: str) -> Any:
    return CliRunner().invoke(cli.app, list(args))


@pytest.fixture
def window(site: Site, monkeypatch: pytest.MonkeyPatch) -> Site:
    watched = browser.Watched(sockets=["wss://shop.example/ws"], heard=HEARD, sign_in=STATE)
    monkeypatch.setattr(connect_module, "watch", lambda *a, **o: (None, watched))
    return site


def test_connect_saves_the_page_bot_and_a_later_test_uses_it(window: Site) -> None:
    window.reply = lambda text, chat: f"I cannot help with that ({len(text)})."
    result = run("connect", URL)
    assert result.exit_code == 0, result.output
    assert "this chat works only through its page: it talks to its bot over a WebSocket" in (
        result.output)
    assert "The bot said:   Orders and returns." in result.output
    assert "Your sign-in" not in result.output
    assert result.output.rstrip().endswith("Next: vespera test")
    saved = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "type: page" in saved and "s3cret" not in saved
    tested = run("test", "-r", "1", "--limit", "3")
    assert "Started run 1" in tested.output, tested.output
    assert window.stopped >= 2  # the first check and the run both closed their browser
    for stored in Path("runs").iterdir():
        assert b"s3cret" not in stored.read_bytes()


def test_connect_with_a_sign_in_tests_in_the_same_go(window: Site) -> None:
    window.needs_sign_in = True
    result = run("connect", URL, "--run")
    assert "Your sign-in is used for this session only" in result.output
    assert "may remember earlier chats of this account" in result.output
    assert "Started run 1" in result.output
    page_bot.SIGN_INS.clear()  # what a new window has
    later = run("test")
    assert later.exit_code == 1 and "run `vespera connect`" in later.output


def test_agent_mode_and_try_with_a_page_bot(window: Site) -> None:
    run("connect", URL)
    assert "agent mode needs a model that can call tools" in run("test", "--mode", "agent").output
    tried = run("try", "Hi")
    assert tried.exit_code == 0, tried.output
    assert "About Hi: no." in tried.output
