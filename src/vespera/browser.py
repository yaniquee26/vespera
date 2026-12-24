"""Watch a real browser while a person chats with a bot, and hand over what the page sent.

Playwright drives a browser already on the computer (Edge on Windows, Chrome elsewhere), or the
Chromium that `python -m playwright install chromium` downloads. The browser starts with an empty
profile and is closed at the end: a sign-in made in the window lives only in this process.

Only what the page itself sends and gets back is read, as a visitor's browser sees it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page, Request, WebSocket

WATCHED_KINDS = frozenset({"fetch", "xhr"})  # what a chat widget sends; not pictures or scripts
CHANNELS: tuple[str | None, ...] = ("msedge", "chrome", None)  # None: Playwright's own Chromium
TICK_MS = 250  # how often the window is looked at while waiting


class BrowserProblem(RuntimeError):
    """The browser could not be started or the page could not be opened."""


class PlaywrightMissing(BrowserProblem):
    """The optional Playwright package is not installed."""


@dataclass(frozen=True)
class Exchange:
    """One request the page sent with its answer, as the browser saw them."""

    method: str
    url: str
    headers: dict[str, str]
    body: str | None
    status: int
    response_headers: dict[str, str]
    response_text: str


@dataclass
class Watched:
    """Everything seen while waiting, for an honest message when no chat was found."""

    exchanges: list[Exchange] = field(default_factory=list)
    sockets: list[str] = field(default_factory=list)  # WebSocket addresses the page wrote to
    closed: bool = False  # the person closed the window before a chat was found


Picker = Callable[[list[Exchange]], Exchange | None]


def _sync_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise PlaywrightMissing("the browser part of Vespera is not installed") from exc
    return sync_playwright()  # pragma: no cover - starts the real driver (tests/e2e)


def _playwright_error() -> type[Exception]:
    try:
        from playwright.sync_api import Error
    except ImportError:  # pragma: no cover - without the browser extra (CI unit tests)
        return RuntimeError
    return Error


def launch(playwright: Any, headless: bool) -> Browser:
    """The first browser that starts: Edge, Chrome, then Playwright's own Chromium."""
    error = _playwright_error()
    for channel in CHANNELS:
        try:
            options: dict[str, Any] = {"headless": headless}
            if channel is not None:
                options["channel"] = channel
            browser: Browser = playwright.chromium.launch(**options)
        except error:
            continue
        return browser
    raise BrowserProblem("no browser could be started: neither Edge nor Chrome was found, and "
                         "Playwright's Chromium is not installed")


def exchange_of(request: Request) -> Exchange | None:
    """What a finished request sent and got back, or None for one that is no chat message."""
    if request.resource_type not in WATCHED_KINDS or request.method != "POST":
        return None
    error = _playwright_error()
    try:
        response = request.response()
        if response is None:
            return None
        return Exchange(
            method=request.method, url=request.url, headers=request.all_headers(),
            body=request.post_data, status=response.status,
            response_headers=response.all_headers(), response_text=response.text(),
        )
    except (error, UnicodeDecodeError):
        return None  # a body the browser no longer holds, or one that is not text


def _note_socket(socket: WebSocket, watched: Watched) -> None:
    def sent(payload: str | bytes) -> None:
        if isinstance(payload, str) and payload.strip() and socket.url not in watched.sockets:
            watched.sockets.append(socket.url)

    socket.on("framesent", sent)


def watch(
    url: str,
    pick: Picker,
    *,
    timeout: float = 600.0,
    act: Callable[[Page], None] | None = None,
    headless: bool = False,
    start: Callable[[], Any] = _sync_playwright,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Exchange | None, Watched]:
    """Open `url` in a fresh browser and wait until `pick` finds the chat message among the
    page's requests, the person closes the window, or `timeout` seconds pass.

    `act` does what a person would in the window (tests type the message with it).
    """
    watched = Watched()
    error = _playwright_error()

    def finished(request: Request) -> None:
        # read at once: a page closed right after the bot's answer takes the bodies with it
        exchange = exchange_of(request)
        if exchange is not None:
            watched.exchanges.append(exchange)

    with start() as playwright:
        browser = launch(playwright, headless)
        try:
            context = browser.new_context()
            context.on("requestfinished", lambda request: finished(request))
            # every tab, also one the chat widget opens itself
            context.on("page", lambda tab: tab.on(
                "websocket", lambda socket: _note_socket(socket, watched)))
            page = context.new_page()
            try:
                page.goto(url)
            except error as exc:
                raise BrowserProblem(f"the page {url} did not open: {_first_line(exc)}") from exc
            if act is not None:
                act(page)
            deadline = clock() + timeout
            while True:
                chosen = pick(watched.exchanges)
                if chosen is not None:
                    return chosen, watched
                if clock() >= deadline:
                    return None, watched
                pages = context.pages
                if not pages:
                    watched.closed = True
                    return None, watched
                try:
                    pages[0].wait_for_timeout(TICK_MS)
                except error:
                    continue  # that tab was just closed: look at the others
        finally:
            try:
                browser.close()
            except error:
                pass  # the person closed it already


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__
