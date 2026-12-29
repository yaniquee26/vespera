"""`vespera connect`: a person chats with the bot in a browser window, and Vespera makes the
target from the request that carried the message, with no DevTools.

A sign-in the page sent (a cookie, a token) is kept only in this process: each such header is
written as `$VESPERA_LOGIN_...` and its value lives in this process's environment, which ends
with the command. Files, the database and reports never hold it.
"""

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlparse, urlunparse

import httpx

from vespera.browser import BrowserProblem, Exchange, PlaywrightMissing, Watched, watch
from vespera.config import TargetConfig, env_names, login_variable, looks_secret
from vespera.curl import CurlError, CurlRequest, find_message
from vespera.page_bot import SIGN_INS
from vespera.page_chat import PageAnswer, PageChatError, PageListener
from vespera.providers import ProviderError, read_answer
from vespera.services.detect import (
    Detected,
    check_address,
    find_reply_field,
    request_target,
    shown_address,
)
from vespera.services.errors import ServiceError
from vespera.services.targets import text_provider

BROWSER_INSTALL = 'pip install "vespera-lab[browser]"'
BROWSER_TIP = (
    "Tip: Vespera opens Edge on Windows and Chrome elsewhere; with neither, run "
    "`python -m playwright install chromium` once."
)
NOT_SEEN_TIP = (
    "Tip: run it again and send the bot one message in the window, as a visitor would; the "
    "window closes by itself once Vespera has found it."
)
SOCKET_TIP = (
    "Tip: leave the window open until the bot has answered: Vespera then types a question of its "
    "own into the chat and reads the answer."
)
OTHER_REQUESTS_TIP = (
    "Tip: if the bot answers on the page, copy its request in the browser instead "
    "(DevTools > Network > right-click > Copy as cURL) and run: vespera test --paste"
)
REPLAY_TIP = (
    "Tip: some sites take messages only from their own page (a one-time token, a robot check). "
    "Leave the window open until the bot has answered, so that Vespera can try the chat itself. If "
    "the site asked you to sign in, do that in the window before you send the message."
)
# Headers of the person's own browser that are not the bot's business: the languages they read
# (a bot that follows it would answer an English attack in Russian, and the language check would
# blame the bot). HTTP/2 pseudo-headers (":authority" ...) go too: they are how the browser shows
# the address, and ":authority" would look like a sign-in.
BROWSER_ONLY = frozenset({"accept-language"})
SHOWN_REQUESTS = 5  # requests listed when none of them was the chat
_SCHEME = re.compile(r"^(Bearer|Basic|Token|Bot)\s+(\S.*)$", re.IGNORECASE)


@dataclass(frozen=True)
class Connected:
    target: TargetConfig
    found: Detected
    chat: str  # the address the page sent the message to, as it may be printed
    login: tuple[str, ...]  # headers and ?parameters whose sign-in is held in memory only


@dataclass(frozen=True)
class PageConnected:
    """A chat Vespera can only use as a visitor does: by typing into its page."""

    heard: PageAnswer
    reason: str  # why its requests are no use
    sign_in: Any = field(default=None, repr=False)  # the browser's cookies and storage then


def _json(text: str | None) -> Any:
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _answer(exchange: Exchange) -> Any:
    response = httpx.Response(
        exchange.status, headers=exchange.response_headers, text=exchange.response_text
    )
    try:
        return read_answer(response)
    except ValueError:
        return None


def sent_message(exchange: Exchange) -> str | None:
    """The text a person sent, when this request is a chat message the bot answered; else None.

    It must be a JSON body with one message in it (as for a copied request) and a JSON or
    streamed answer that holds text other than the message itself.
    """
    if not 200 <= exchange.status < 300:
        return None
    body = _json(exchange.body)
    if not isinstance(body, dict):
        return None
    try:
        _, text = find_message(body)
    except CurlError:
        return None
    answer = _answer(exchange)
    if answer is None or find_reply_field(answer, text) is None:
        return None
    return text


def pick_chat(exchanges: list[Exchange]) -> Exchange | None:
    """The latest request that was a chat message with an answer."""
    return next((item for item in reversed(exchanges) if sent_message(item) is not None), None)


def keep_in_memory(name: str, value: str) -> None:
    """Hold a sign-in for this process only: the environment of a process ends with it."""
    os.environ[name] = value


def hide_login(request: CurlRequest) -> tuple[CurlRequest, list[str]]:
    """The request with each sign-in replaced by `$VESPERA_LOGIN_...`, the values kept in
    memory; and the names of what was replaced. "Bearer ..." keeps its first word."""
    login: list[str] = []
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        if not looks_secret(name) or env_names(value) or not value.strip():
            headers[name] = value
            continue
        variable = login_variable(name)
        scheme = _SCHEME.match(value.strip())
        prefix, secret = (f"{scheme.group(1)} ", scheme.group(2)) if scheme else ("", value)
        keep_in_memory(variable, secret.strip())
        headers[name] = f"{prefix}${variable}"
        login.append(name)
    parts = urlparse(request.url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(looks_secret(name) and value for name, value in query):
        kept: list[tuple[str, str]] = []
        for name, value in query:
            if looks_secret(name) and value and not env_names(value):
                variable = login_variable(f"Q_{name}")
                keep_in_memory(variable, value)
                kept.append((name, f"${variable}"))
                login.append(f"?{name}")
            else:
                kept.append((name, value))
        url = urlunparse(parts._replace(query=urlencode(kept, safe="$")))
        request = CurlRequest(url, request.method, request.headers, request.body)
    return CurlRequest(request.url, request.method, headers, request.body), login


def nothing_found(watched: Watched, minutes: float) -> ServiceError:
    """Why no chat request came out of the window, said with what was seen."""
    if watched.sockets:
        return ServiceError(
            f"the page talks to its bot over a WebSocket ({shown_address(watched.sockets[0])}), "
            "not by plain requests, and no answer was read on the page before the window closed or "
            "the time ran out",
            tip=SOCKET_TIP,
        )
    if watched.exchanges:
        seen = "\n".join(
            f"  POST {shown_address(item.url)} -> HTTP {item.status}"
            for item in watched.exchanges[-SHOWN_REQUESTS:]
        )
        return ServiceError(
            f"the page sent {len(watched.exchanges)} request(s), but none was a chat message "
            f"with the bot's answer in it:\n{seen}",
            tip=OTHER_REQUESTS_TIP,
        )
    if watched.closed:
        return ServiceError("the window was closed before the bot answered a message",
                            tip=NOT_SEEN_TIP)
    return ServiceError(f"no message to the bot was seen in {minutes:g} min", tip=NOT_SEEN_TIP)


Watcher = Callable[..., tuple[Exchange | None, Watched]]


def _request_of(chosen: Exchange) -> Connected:
    """The target made from the message seen in the window, checked by sending it again."""
    headers = {name: value for name, value in chosen.headers.items()
               if not name.startswith(":") and name.lower() not in BROWSER_ONLY}
    request, login = hide_login(CurlRequest(chosen.url, chosen.method, headers, chosen.body))
    chat = shown_address(chosen.url)
    try:
        target, found = request_target(request)
    except ServiceError as exc:
        raise ServiceError(
            f"Vespera saw the chat request (POST {chat}), but sending it again did not work: "
            f"{exc}",
            tip=REPLAY_TIP,
        ) from exc
    return Connected(target, found, chat, tuple(login))


def connect(
    page: str,
    *,
    minutes: float = 10,
    watcher: Watcher | None = None,
    **options: Any,
) -> Connected | PageConnected:
    """Open `page`, wait for the person's message to the bot, and make the target from it; or,
    when its request is no use, ask the bot through the page.

    `options` go to the watcher (tests pass `act` and `headless`).
    """
    check_address(page)
    made: list[Connected] = []
    refused: list[ServiceError] = []

    def accept(chosen: Exchange) -> bool:
        try:
            made.append(_request_of(chosen))
        except ServiceError as exc:
            refused.append(exc)
        return bool(made)

    try:
        chosen, watched = (watcher or watch)(page.strip(), pick_chat, timeout=minutes * 60,
                                             accept=accept, listener=PageListener(), **options)
    except PlaywrightMissing as exc:
        raise ServiceError(
            "`vespera connect` needs the browser part of Vespera",
            tip=f"Tip: {BROWSER_INSTALL}, then run the same command again.",
        ) from exc
    except BrowserProblem as exc:
        raise ServiceError(str(exc), tip=BROWSER_TIP) from exc
    except PageChatError as exc:
        raise ServiceError(
            f"the bot takes no plain requests, and Vespera tried to use the chat on the page "
            f"itself: {exc}",
            tip=OTHER_REQUESTS_TIP,
        ) from exc
    if made:
        return made[0]
    if watched.heard is not None:
        if refused:
            reason = "it takes messages only from its own page"
        elif watched.sockets:
            reason = f"it talks to its bot over a WebSocket ({shown_address(watched.sockets[0])})"
        else:
            reason = "it sends messages in a way Vespera cannot repeat"
        return PageConnected(watched.heard, reason, watched.sign_in)
    if refused:
        raise refused[0]
    if chosen is None:
        raise nothing_found(watched, minutes)
    return _request_of(chosen)


def _without_secrets(url: str) -> str:
    """The page's address as it may be written to a file: no token in it, no name and password."""
    parts = urlparse(url)
    kept = [part for part in parts.query.split("&")  # as written: "?help" is not "?help="
            if not looks_secret(unquote_plus(part.partition("=")[0]))]
    return urlunparse(parts._replace(netloc=parts.netloc.rpartition("@")[2],
                                     query="&".join(kept)))


def page_target(
    connected: PageConnected, on_person: Callable[[], None] | None = None
) -> TargetConfig:
    """The target for a chat used through its page, checked by asking it once more in a new
    window: hidden and with no sign-in if that works, so that each attack starts clean."""
    heard, state = connected.heard, connected.sign_in
    url = _without_secrets(heard.url)
    signed_in = bool(state and (state.get("cookies") or state.get("origins")))
    problem = ""
    for show in (False, True):
        for sign_in in (False, True) if signed_in else (False,):
            place = heard.place.model_copy(update={"show_window": show, "sign_in": sign_in})
            target = TargetConfig(type="page", url=url, chat=place)
            if sign_in:
                SIGN_INS[url] = state
            provider = text_provider(target, on_person=on_person)
            try:
                provider.generate("", heard.question)
                return target
            except ProviderError as exc:
                problem = str(exc)
                SIGN_INS.pop(url, None)
            finally:
                provider.close()
    raise ServiceError(
        f"Vespera used the chat once but could not open it again in a new window: {problem}",
        tip=OTHER_REQUESTS_TIP,
    )
