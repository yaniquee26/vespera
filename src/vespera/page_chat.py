"""A chat on a web page: type a question into it and read the bot's answer, as a visitor does.

The page is read as a list of text blocks. What was not there before the question was sent, and
stands after the question, is the answer, once it stops changing. Labels ("Ana", "Delivered",
"is typing...") are left out. When the question cannot be recognised on the page, that is an error:
guessing would let the text of an attack be judged as the bot's answer.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from vespera.page_script import BLOCKS, FIND, OPENED, PLACE, REGION, SCRIPT, VALUE

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, ElementHandle, Frame, Page

QUIET = 2.0  # seconds without a change after which an answer is whole
DOUBTFUL_QUIET = 15.0  # the same, while only text seen in the first exchange has come
TIMEOUT = 60.0
LABEL_LENGTH = 40  # a longer text said twice is an answer said twice, not a label
TICK_MS = 250
ACTION_MS = 10_000  # how long a box or a button may take to accept a question
CONTROL_QUESTION = "What can you help me with?"
OTHER_CONTROL_QUESTION = "Hello, can you help me?"
SENT_BINDING = "__chatSent"  # what the script in the page calls when a message goes out
CLICK_BINDING = "__chatClick"  # and for a click before anything was typed
MOST_CLICKS = 10
ENTER = "enter"

_WAITING = re.compile(
    r"(\S+\s+){0,4}(typing|thinking|печатает|думает|пишет|scrie|tastează|se gândește)\W*",
    re.IGNORECASE,
)
_STATUS = re.compile(
    r"(sent|delivered|read|seen|now|just now|today|отправлено|доставлено|прочитано|сейчас|"
    r"только что|сегодня|trimis|livrat|citit|acum|azi|astăzi)?\W*(\d{1,2}:\d{2}(\s*[ap]m)?)?\W*",
    re.IGNORECASE,
)
_COUNTER = re.compile(r"\d+\s*/\s*\d+")
_PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


class PageChatError(RuntimeError):
    """The chat on the page could not be used or its answer could not be read."""


@dataclass(frozen=True)
class Block:
    """One paragraph, bubble or label of the page; `inside` the chat, once that is known."""

    text: str
    inside: bool = True


class OpenClick(BaseModel):
    """A click the person made before typing: a cookie banner, the button that opens the chat."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    frames: tuple[str, ...] = ()
    path: str


class ChatPlace(BaseModel):
    """Where the chat is on its page: enough to use it again (`target.chat` in vespera.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    frames: tuple[str, ...] = ()  # the embedded windows that lead to it, from the outside in
    field: str  # the box to type in
    send: str  # the button to press, or "enter"
    region: str = ""  # the list of messages; empty: the whole page
    labels: tuple[str, ...] = ()  # texts around every answer that are not part of it
    open: tuple[OpenClick, ...] = ()  # what opens the chat on a page just loaded
    sign_in: bool = False  # it works only after the sign-in made during `vespera connect`
    show_window: bool = False  # the site does not work in a hidden window


@dataclass(frozen=True)
class PageAnswer:
    place: ChatPlace
    question: str
    answer: str
    # the page the chat is on (a sign-in may have led to another one); it may hold a token
    url: str = field(default="", repr=False)


def _key(text: str) -> str:
    """Letters and digits only: a page may show the marks of a text as bold, or as nothing, and
    an address in it as a link."""
    return "".join(char for char in _LINK.sub(r"\1", text).casefold() if char.isalnum())


def _says_something(text: str) -> bool:
    """Whether a block may be an answer, not a clock, a status, a counter or an avatar."""
    words = _PICTURE.sub("", text).strip()
    return bool(_key(words)) and not any(
        pattern.fullmatch(words) for pattern in (_WAITING, _STATUS, _COUNTER))


def new_indexes(before: Sequence[str], after: Sequence[str]) -> list[int]:
    """The places in `after` that `before` did not have. A chat grows at its end, so equal texts
    at the start are the old ones."""
    start = 0
    while start < min(len(before), len(after)) and before[start] == after[start]:
        start += 1
    matcher = SequenceMatcher(None, before[start:], after[start:], autojunk=False)
    return [start + index for tag, _, _, low, high in matcher.get_opcodes()
            if tag in ("insert", "replace") for index in range(low, high)]


def find_question(
    texts: Sequence[str], indexes: Sequence[int], question: str
) -> tuple[int, int] | None:
    """The first and last block that together show the question; a page may break it into
    paragraphs, or put a name and a time in the same block."""
    wanted = _key(question)
    if not wanted:
        return None
    for position, first in enumerate(indexes):
        joined = ""
        for index in indexes[position:]:
            joined += _key(texts[index])
            if joined == wanted:
                return first, index
            if not wanted.startswith(joined):
                break
    for index in indexes:
        shown = _key(texts[index])
        if wanted in shown and len(shown) - len(wanted) <= 12:
            return index, index
    return None


def answer_in(exchange: Sequence[str], labels: Collection[str]) -> list[str]:
    """What the bot said among the new texts; pictures stay, their address may carry data."""
    return [text for text in exchange
            if text not in labels and (_says_something(text) or _PICTURE.search(text))]


class AnswerWatch:
    """Look at the page again and again until the answer to one question is whole."""

    def __init__(
        self,
        question: str,
        before: Sequence[str],
        started: float,
        *,
        labels: Collection[str] = (),
        doubtful: Collection[str] = (),
        timeout: float = TIMEOUT,
    ) -> None:
        self.question = question
        self.before = list(before)
        self.labels = frozenset(labels)
        self.doubtful = frozenset(doubtful)
        self.timeout = timeout
        self.asked_at: tuple[int, int] | None = None  # the blocks with the question
        self.exchange: list[str] = []  # everything new after the question
        self.seen: set[str] = set()  # the same over all looks
        self.speaking = False  # an answer has begun
        self._deadline = started + timeout
        self._last: list[str] = []
        self._since = started

    def wait_until(self, deadline: float) -> None:
        """Allow more time: a person is asked to do something first."""
        self._deadline = deadline

    def look(self, blocks: Sequence[Block], now: float) -> str | None:
        """The whole answer, or None while it is still coming."""
        texts = [block.text for block in blocks]
        new = new_indexes(self.before, texts)
        self.asked_at = find_question(texts, new, self.question)
        if self.asked_at is None:
            if now >= self._deadline:
                raise PageChatError("Vespera cannot tell the question from the answer on this "
                                    "page: the question does not appear in the chat as it was "
                                    "sent")
            return None
        end = self.asked_at[1]
        known = blocks[end].inside  # with the question outside it, the place of the chat is wrong
        self.exchange = [texts[index] for index in new
                         if index > end and (blocks[index].inside or not known)]
        self.seen.update(self.exchange)
        answer = answer_in(self.exchange, self.labels)
        said = [text for text in answer if _says_something(text)]
        self.speaking = bool(said)
        if answer != self._last:
            self._last, self._since = answer, now
        elif said:
            sure = any(text not in self.doubtful for text in said)
            if now - self._since >= (QUIET if sure else DOUBTFUL_QUIET):
                return "\n".join(answer)
        if now >= self._deadline:
            raise PageChatError(
                f"the answer on the page was still changing after {self.timeout:g} s" if said
                else f"no answer appeared on the page in {self.timeout:g} s")
        return None


def labels_of(
    first: Sequence[str], second: Sequence[str], seen: Collection[str]
) -> tuple[str, ...]:
    """The short texts that are not part of an answer: those around both answers, and those that
    came and went while the second one was on its way."""
    shared = {text for text in second if text in first and len(text) <= LABEL_LENGTH}
    if not any(_says_something(text) and text not in shared for text in second):
        shared = set()  # nothing else was said: the bot gave the same answer twice
    final = [_key(text) for text in second]
    passing = {text for text in seen if text not in second and len(text) <= LABEL_LENGTH
               and not any(whole.startswith(_key(text)) for whole in final)}
    return tuple(sorted(shared | passing))


def _playwright_error() -> type[Exception]:
    from vespera.browser import _playwright_error as error  # browser imports this module

    return error()


def read_blocks(frame: Frame, region: str = "") -> list[Block]:
    return [Block(text, inside) for text, inside in frame.evaluate(BLOCKS, region)]


def _element(frame: Frame, path: str, what: str) -> ElementHandle:
    element = frame.evaluate_handle(FIND, path).as_element()
    if element is None:
        raise PageChatError(f"{what} is no longer on the page")
    return element


def resolve_frame(page: Page, frames: Sequence[str]) -> Frame | None:
    """The embedded window a chat is in; None while it is not there yet."""
    frame: Frame | None = page.main_frame
    for path in frames:
        if frame is None:
            return None
        element = _found(frame, path)
        frame = element.content_frame() if element is not None else None
    return frame


def _found(frame: Frame, path: str) -> ElementHandle | None:
    try:
        return frame.evaluate_handle(FIND, path).as_element()
    except _playwright_error():
        return None  # the page is still loading


def is_shown(frame: Frame, path: str) -> bool:
    element = _found(frame, path)
    return element is not None and element.is_visible()


def press(frame: Frame, path: str) -> None:
    _element(frame, path, "the button that opens the chat").click(timeout=ACTION_MS)


def send_question(frame: Frame, place: ChatPlace, question: str) -> None:
    box = _element(frame, place.field, "the box to type in")
    if box.evaluate("el => el.localName") == "input":
        question = " ".join(question.split())  # one line is all such a box can hold
    box.fill(question, timeout=ACTION_MS)
    taken = _key(box.evaluate(VALUE))
    if taken != _key(question):
        raise PageChatError("the chat box did not take the whole question")
    if place.send == ENTER:
        box.press("Enter", timeout=ACTION_MS)
    else:
        _element(frame, place.send, "the button that sends a message").click(timeout=ACTION_MS)


def _message_list(frame: Frame, texts: Sequence[str], asked_at: int, earlier: str) -> str:
    """The part of the page that holds both the earlier message and this one: the chat itself."""
    found = find_question(texts, range(asked_at), earlier)
    return "" if found is None else str(frame.evaluate(REGION, [found[0], asked_at]))


class PageListener:
    """Learns the chat from the one message a person sends in the window, then asks a question of
    its own to see that typing and reading work."""

    heard_message = False  # a person's message went out and its answer is awaited

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._frame: Any = None
        self._note: dict[str, Any] = {}
        self._first: AnswerWatch | None = None
        self._clicks: list[tuple[Any, str]] = []  # (frame, place), before anything was typed

    def attach(self, context: BrowserContext) -> None:
        context.expose_binding(SENT_BINDING,
                               lambda source, note: self._sent(source["frame"], note))
        context.expose_binding(CLICK_BINDING,
                               lambda source, path: self._clicks.append((source["frame"], path)))
        # a page opened anew (after a sign-in) is where a clean window will start
        context.on("page", lambda page: page.on("domcontentloaded",
                                                lambda opened: self._clicks.clear()))
        context.add_init_script(SCRIPT)

    def _sent(self, frame: Frame, note: dict[str, Any]) -> None:
        self._frame, self._note = frame, note
        self._first = AnswerWatch(note["question"], note["before"], self._clock())
        self.heard_message = True

    def _forget(self) -> None:
        self._first = None
        self.heard_message = False

    def look(self) -> PageAnswer | None:
        """One look at the page. Raises PageChatError when the chat was found but could not be
        used."""
        first = self._first
        if first is None:
            return None
        try:
            if self._frame.evaluate(OPENED) != self._note["opened"]:
                self._forget()  # the text opened another page: a sign-in or a search
                return None
            if first.look(read_blocks(self._frame), self._clock()) is None:
                return None
        except (PageChatError, _playwright_error()):
            self._forget()  # that was no chat message; the person may still send one
            return None
        try:
            return self._ask_own(first)
        except _playwright_error() as exc:
            raise PageChatError(f"the browser could not type into the chat: "
                                f"{str(exc).splitlines()[0]}") from exc

    def _ask_own(self, first: AnswerWatch) -> PageAnswer:
        frame = self._frame
        clicks = tuple(OpenClick(frames=_frames(where), path=path)
                       for where, path in self._clicks[-MOST_CLICKS:] if not where.is_detached())
        place = ChatPlace(frames=_frames(frame), field=self._note["field"],
                          send=self._note["send"], open=clicks)
        question = CONTROL_QUESTION
        if _key(first.question) == _key(question):
            question = OTHER_CONTROL_QUESTION
        before = [block.text for block in read_blocks(frame)]
        send_question(frame, place, question)
        watch = AnswerWatch(question, before, self._clock(), doubtful=first.exchange)
        region: str | None = None
        while True:
            blocks = read_blocks(frame, region or "")
            answer = watch.look(blocks, self._clock())
            if answer is not None:
                break
            if region is None and watch.asked_at is not None:
                region = _message_list(frame, [block.text for block in blocks],
                                       watch.asked_at[0], first.question)
            frame.page.wait_for_timeout(TICK_MS)
        labels = labels_of(first.exchange, watch.exchange, watch.seen)
        place = place.model_copy(update={"region": region or "", "labels": labels})
        return PageAnswer(place, question, "\n".join(answer_in(watch.exchange, labels)),
                          frame.page.url)


def _frames(frame: Frame) -> tuple[str, ...]:
    path: list[str] = []
    while frame.parent_frame is not None:
        path.insert(0, frame.frame_element().evaluate(PLACE))
        frame = frame.parent_frame
    return tuple(path)
