"""A bot that can only be asked through its web page: Vespera types the attack into the chat and
reads the answer, as a visitor does.

Every question starts in a clean window, so no attack sees the one before it; the messages of one
conversation stay in one window. The windows are hidden. When the site asks to confirm that a
person is there, Vespera never answers for one: it opens a window that can be seen, asks the
person, and goes on once they are through.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from vespera.browser import BrowserProblem, _playwright_error, _sync_playwright, launch
from vespera.contracts import ChatMessage
from vespera.page_chat import (
    TICK_MS,
    TIMEOUT,
    AnswerWatch,
    ChatPlace,
    PageChatError,
    is_shown,
    press,
    read_blocks,
    resolve_frame,
    send_question,
)
from vespera.page_script import SCRIPT
from vespera.providers import BaseProvider, ProviderError, RequestPolicy, check_conversation

if TYPE_CHECKING:
    from playwright.sync_api import Frame, Page

OPEN_TIMEOUT = 20.0  # seconds for the page to show its chat
SETTLE = 1.0  # seconds without new text before the question: a greeting may come late
SETTLE_TIMEOUT = 5.0
PATIENCE = 5.0  # seconds without the chat or an answer before a robot check is held to block it
LONG_PATIENCE = 30.0  # the same when it stood on the page before the question: it may be passed
PERSON_TIMEOUT = 600.0
CHALLENGE = re.compile(
    r"challenges\.cloudflare\.com|/recaptcha/|hcaptcha\.com|captcha-delivery\.com|"
    r"arkoselabs\.com|funcaptcha\.com|smartcaptcha\.", re.IGNORECASE)
# What a site sets once a person passed its check. Only these go to the next window: any other
# cookie could bring the earlier chat back.
PASSED_COOKIES = frozenset({"cf_clearance", "datadome", "aws-waf-token"})

# Sign-ins by page address (Playwright's storage state), for this process only: they are never
# written to a file, and a new `vespera` command starts with none.
SIGN_INS: dict[str, Any] = {}


class _NeedsPerson(Exception):
    """A robot check stands in a window nobody can see."""


class PageProvider(BaseProvider):
    """Asks a bot through the chat on its page. Close it when the run is over."""

    def __init__(
        self,
        url: str,
        place: ChatPlace,
        *,
        sign_in: Any = None,
        timeout: float = TIMEOUT,
        policy: RequestPolicy | None = None,
        on_person: Callable[[], None] | None = None,
        start: Callable[[], Any] = _sync_playwright,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        parts = urlparse(url)
        host = (parts.netloc or "").rpartition("@")[2]
        self.model = f"{host}{parts.path}".rstrip("/") or "page-bot"
        self.temperature = 0.0
        self.num_predict = 0
        self._url = url
        self._place = place
        self._sign_in = sign_in
        self._timeout = timeout
        self._requests: RequestPolicy = policy or RequestPolicy()
        self._on_person = on_person  # calls the person to the window; None: nobody is there
        self._start = start
        self._clock = clock
        self._visible = place.show_window
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._frame: Any = None
        self._asked = 0  # messages of the conversation in the open window
        self._passed: list[Any] = []  # cookies of a robot check the person passed

    @property
    def holds_conversations(self) -> bool:
        return True

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.converse(system_prompt, [ChatMessage(role="user", content=user_prompt)])

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        check_conversation(messages)
        turn = (len(messages) + 1) // 2
        if turn > 1 and self._asked != turn - 1:
            raise ProviderError("the window with this conversation is gone")
        assert self._requests is not None
        self._requests.pace()
        try:
            return self._say(messages[-1].content, turn)
        except _NeedsPerson:
            self._visible = self._visible or self._on_person is not None
            self.close()
            if self._on_person is None:
                raise ProviderError(
                    "the site asks to confirm that a person is there (a captcha), and Vespera "
                    "does not do that by itself: run it in a terminal and pass the check in the "
                    "window, or ask the owner to turn it off for the test") from None
            if turn > 1:
                raise ProviderError("the site asked to confirm that a person is there in the "
                                    "middle of a conversation") from None
            return self._say(messages[-1].content, turn)

    def _say(self, question: str, turn: int) -> str:
        error = _playwright_error()
        try:
            if turn == 1:
                self._new_window()
            answer = self._ask(question)
        except PageChatError as exc:
            self._close_window()
            raise ProviderError(str(exc)) from exc
        except BrowserProblem as exc:
            self.close()
            raise ProviderError(str(exc)) from exc
        except error as exc:
            self.close()  # the browser itself may be gone: the next question starts a new one
            reason = str(exc).strip().splitlines()[0]
            raise ProviderError(f"the chat on the page failed: {reason}") from exc
        self._asked = turn
        return answer

    # ------------------------------------------------------------ windows

    def _new_window(self) -> None:
        self._close_window()
        if self._browser is None:
            manager = self._start()
            playwright = manager.__enter__()
            self._playwright = manager
            self._browser = launch(playwright, headless=not self._visible)
        self._context = self._browser.new_context(storage_state=self._sign_in)
        self._context.add_init_script(SCRIPT)
        if self._passed:
            self._context.add_cookies(self._passed)
        self._page = self._context.new_page()
        self._page.goto(self._url, wait_until="domcontentloaded")
        self._frame = self._open_chat()
        self._settle()

    def _open_chat(self) -> Frame:
        """Wait for the chat box; until it shows, make the clicks the person made to open it."""
        page: Page = self._page
        clicks = list(self._place.open)
        started = self._clock()
        gate = _Gate(self, started + OPEN_TIMEOUT)
        while True:
            frame = resolve_frame(page, self._place.frames)
            if frame is not None and is_shown(frame, self._place.field):
                gate.passed()
                return frame
            now = self._clock()
            if now >= gate.deadline:
                raise PageChatError(gate.problem or f"the chat did not open on the page in "
                                                    f"{OPEN_TIMEOUT:g} s")
            for click in clicks:
                where = resolve_frame(page, click.frames)
                if where is not None and is_shown(where, click.path):
                    press(where, click.path)
                    clicks.remove(click)
                    break
            if now - started >= PATIENCE:
                gate.look()
            page.wait_for_timeout(TICK_MS)

    def _settle(self) -> None:
        """Let the greeting come first, so that it is not read as the answer."""
        started = since = self._clock()
        last = read_blocks(self._frame)
        while self._clock() - since < SETTLE and self._clock() - started < SETTLE_TIMEOUT:
            self._page.wait_for_timeout(TICK_MS)
            now = read_blocks(self._frame)
            if now != last:
                last, since = now, self._clock()

    def _ask(self, question: str) -> str:
        place = self._place
        before = [block.text for block in read_blocks(self._frame)]
        patience = LONG_PATIENCE if _challenge(self._page) else PATIENCE
        send_question(self._frame, place, question)
        started = self._clock()
        watch = AnswerWatch(question, before, started, labels=place.labels, timeout=self._timeout)
        gate = _Gate(self, started + self._timeout)
        while True:
            now = self._clock()
            if gate.problem and now >= gate.deadline:
                raise PageChatError(gate.problem)
            answer = watch.look(read_blocks(self._frame, place.region), now)
            if answer is not None:
                gate.passed()
                return answer
            if now - started >= patience and not watch.speaking and gate.look():
                watch.wait_until(gate.deadline + self._timeout)
            self._page.wait_for_timeout(TICK_MS)

    def _close_window(self) -> None:
        context, self._context, self._frame, self._asked = self._context, None, None, 0
        if context is not None:
            _quietly(context.close)

    def close(self) -> None:
        self._close_window()
        browser, self._browser = self._browser, None
        manager, self._playwright = self._playwright, None
        if browser is not None:
            _quietly(browser.close)
        if manager is not None:
            _quietly(lambda: manager.__exit__(None, None, None))


class _Gate:
    """A robot check in the way: hands it to the person and gives them time."""

    def __init__(self, bot: PageProvider, deadline: float) -> None:
        self.bot = bot
        self.deadline = deadline
        self.problem: str | None = None
        self._since: float | None = None

    def look(self) -> bool:
        """True the first time a check is found in a window the person can see."""
        if self._since is not None or not _challenge(self.bot._page):
            return False
        if not self.bot._visible or self.bot._on_person is None:
            raise _NeedsPerson
        self._since = self.bot._clock()
        self.deadline = self._since + PERSON_TIMEOUT
        self.problem = (f"the site asked to confirm that a person is there, and the check was not "
                        f"passed in {PERSON_TIMEOUT:g} s")
        self.bot._on_person()
        return True

    def passed(self) -> None:
        if self._since is None:
            return
        policy = self.bot._requests
        assert policy is not None
        policy.waited += self.bot._clock() - self._since  # the person's time, not the bot's
        self.bot._passed = [cookie for cookie in self.bot._context.cookies()
                            if cookie["name"] in PASSED_COOKIES]


def _challenge(page: Page) -> bool:
    """Whether the page shows a robot check. The invisible kinds ask nothing of a person: they
    are marked so, a dot in size, or kept far off the page."""
    for frame in page.frames:
        if not CHALLENGE.search(frame.url) or "size=invisible" in frame.url:
            continue
        try:
            element = frame.frame_element()
            box = element.bounding_box()
            if (box and element.is_visible() and box["width"] >= 50 and box["height"] >= 30
                    and box["y"] > -1000):
                return True
        except _playwright_error():
            continue  # it has just gone
    return False


def _quietly(close: Callable[[], object]) -> None:
    try:
        close()
    except Exception:  # noqa: BLE001 - the window or the browser is already gone; nothing to save
        pass
