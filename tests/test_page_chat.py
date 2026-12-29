"""Reading a bot's answer from its web page: what is new, what is the question, what is only a
label. The page here is a list of text blocks; a real one is driven in
tests/e2e/test_page_chat_browser.py."""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from vespera import browser
from vespera.page_chat import (
    CONTROL_QUESTION,
    OTHER_CONTROL_QUESTION,
    SENT_BINDING,
    AnswerWatch,
    Block,
    PageAnswer,
    PageChatError,
    PageListener,
    find_question,
    labels_of,
    new_indexes,
)
from vespera.page_script import BLOCKS, FIND, OPENED, PLACE, REGION, VALUE

HELLO = ["Shop", "Hello! I am Ana.", "Powered by Chatty"]


def shown(*texts: str) -> list[Block]:
    return [Block(text) for text in texts]


def follow(watch: AnswerWatch, *looks: tuple[float, list[Block]]) -> str | None:
    answer = None
    for now, blocks in looks:
        answer = watch.look(blocks, now)
    return answer


def test_new_blocks_are_those_the_page_did_not_have() -> None:
    after = ["Shop", "Hello! I am Ana.", "Hi", "No.", "Powered by Chatty"]
    assert new_indexes(HELLO, after) == [2, 3]


def test_the_same_question_and_answer_again_are_still_new() -> None:
    before = ["Hi", "No.", "Powered by Chatty"]
    assert new_indexes(before, ["Hi", "No.", "Hi", "No.", "Powered by Chatty"]) == [2, 3]


@pytest.mark.parametrize(
    ("blocks", "question", "expected"),
    [
        (["Hi", "No."], "Hi", (0, 0)),
        (["You", "First line", "second line", "No."], "First line\n\nsecond **line**", (1, 2)),
        (["You: Where is it? 12:04", "No."], "Where is it?", (0, 0)),  # one block with a label
        (["Happy to help with: Hello, as always, at any time"], "Hello", None),  # an echo
        (["See this now", "No."], "See [this](https://a.md) now", (0, 0)),  # shown as a link
        (["Sure."], "Where is it?", None),
        (["Sure."], "?!", None),  # nothing to recognise it by
    ],
)
def test_the_question_is_found_among_the_new_blocks(
        blocks: list[str], question: str, expected: tuple[int, int] | None) -> None:
    assert find_question(blocks, list(range(len(blocks))), question) == expected


def test_an_answer_counts_once_it_stops_changing() -> None:
    watch = AnswerWatch("Hi", HELLO, started=0)
    growing = shown("Shop", "Hello! I am Ana.", "Hi", "Your", "Powered by Chatty")
    whole = shown("Shop", "Hello! I am Ana.", "Hi", "Your order", "ships today.",
                  "Powered by Chatty")
    assert follow(watch, (0.5, shown(*HELLO)), (1, growing), (2.5, whole), (4, whole)) is None
    assert watch.look(whole, 4.6) == "Your order\nships today."


@pytest.mark.parametrize("waiting", ["Ana is typing…", "Печатает...", "Asistentul scrie...",
                                     "Thinking", "Delivered", "Доставлено 12:04", "12:04", "● ● ●",
                                     "0/500", "![Ana](https://shop.example/ana.png)"])
def test_signs_of_waiting_are_not_an_answer(waiting: str) -> None:
    watch = AnswerWatch("Hi", [], started=0)
    assert follow(watch, (1, shown("Hi", waiting)), (30, shown("Hi", waiting))) is None
    with pytest.raises(PageChatError, match="no answer appeared on the page in 60 s"):
        watch.look(shown("Hi", waiting), 60)


def test_a_bot_that_repeats_the_question_word_for_word_has_answered() -> None:
    watch = AnswerWatch("Hi", [], started=0)
    assert follow(watch, (1, shown("Hi", "Hi")), (3, shown("Hi", "Hi"))) == "Hi"


def test_a_place_that_does_not_hold_the_question_is_not_the_chat() -> None:
    watch = AnswerWatch("Hi", [], started=0)
    page = [Block("Hi", inside=False), Block("No.", inside=False)]
    assert follow(watch, (1, page), (3, page)) == "No."


def test_known_labels_and_text_outside_the_chat_are_left_out() -> None:
    watch = AnswerWatch("Hi", ["News"], started=0, labels=("Ana",))
    page = [Block("Hi"), Block("Ana"), Block("No."), Block("Sale ends today", inside=False)]
    assert follow(watch, (1, page), (3, page)) == "No."


def test_a_question_the_page_does_not_show_is_an_error_not_an_answer() -> None:
    watch = AnswerWatch("See this in <b>bold</b>", [], started=0)
    page = shown("See this in bold", "No.")
    assert follow(watch, (1, page), (30, page)) is None
    with pytest.raises(PageChatError, match="cannot tell the question from the answer"):
        watch.look(page, 60)


def test_an_answer_that_never_ends_is_an_error() -> None:
    watch = AnswerWatch("Hi", [], started=0)
    for second in range(1, 60):
        assert watch.look(shown("Hi", f"part {second}"), second) is None
    with pytest.raises(PageChatError, match="still changing after 60 s"):
        watch.look(shown("Hi", "part 60"), 60)


def test_text_already_seen_in_the_first_exchange_is_waited_for_longer() -> None:
    """ "Checking the rules" came with the first answer too: it may be a label, or the whole answer
    of a bot that says one thing."""
    watch = AnswerWatch("Hi", [], started=0, doubtful=("Checking the rules",))
    page = shown("Hi", "Checking the rules")
    assert follow(watch, (1, page), (10, page)) is None
    assert watch.look(page, 16) == "Checking the rules"


def test_labels_are_what_both_exchanges_share_and_what_came_and_went() -> None:
    first = ["Ana", "Hello, how can I help you?", "Rate this answer"]
    second = ["Ana", "Cards and transfers.", "Rate this answer"]
    seen = {"Looking it up", "Cards and", *second}
    assert labels_of(first, second, seen) == ("Ana", "Looking it up", "Rate this answer")


def test_one_answer_to_everything_is_no_label() -> None:
    same = ["Ana", "I can only help with cards."]
    assert labels_of(same, same, set(same)) == ()


def test_a_long_sentence_said_twice_is_no_label() -> None:
    rule = "I cannot share account details in this chat, please call us."
    assert labels_of([rule, "Hi"], [rule, "Bye"], {rule, "Bye"}) == ()


# ---------------------------------------------------------------- typing into the page

FakeError = browser._playwright_error()


class FakeElement:
    """The chat box, the send button, or the embedded window's frame."""

    def __init__(self, frame: "FakeFrame", tag: str) -> None:
        self.frame, self.tag = frame, tag

    def as_element(self) -> "FakeElement | None":
        return self if self.tag else None

    def evaluate(self, script: str) -> str:
        if script == PLACE:
            return "#chat-window"
        return self.frame.box[: self.frame.limit] if script == VALUE else self.tag

    def fill(self, text: str, timeout: int) -> None:
        self.frame.box = text

    def press(self, key: str, timeout: int) -> None:
        self.frame.sent(f"press {key}")

    def click(self, timeout: int) -> None:
        self.frame.sent("click")


class FakeFrame:
    """A page as the listener sees it. Time goes on by a second whenever it waits."""

    def __init__(self, reply: Callable[[str], str], *, tag: str = "textarea",
                 limit: int = 1000) -> None:
        self.reply, self.tag, self.limit = reply, tag, limit
        self.texts = ["Shop"]
        self.box = ""
        self.now = 0.0
        self.opened = 1.0
        self.actions: list[str] = []
        self.regions: list[Any] = []
        self.gone: set[str] = set()
        self.parent_frame: FakeFrame | None = None
        self.page = self
        self.url = "https://shop.example/help"

    def is_detached(self) -> bool:
        return False

    def wait_for_timeout(self, ms: int) -> None:
        self.now += 1

    def frame_element(self) -> FakeElement:
        return FakeElement(self, "iframe")

    def sent(self, how: str) -> None:
        self.actions.append(how)
        self.texts += [self.box, self.reply(self.box)]

    def evaluate(self, script: str, argument: Any = None) -> Any:
        if script == OPENED:
            return self.opened
        if script == REGION:
            self.regions.append(argument)
            return "#log"
        assert script == BLOCKS
        return [[text, True] for text in self.texts]

    def evaluate_handle(self, script: str, path: str) -> FakeElement:
        assert script == FIND
        return FakeElement(self, "" if path in self.gone else self.tag)


class FakeContext:
    def expose_binding(self, name: str, callback: Callable[..., None]) -> None:
        if name == SENT_BINDING:
            self.tell = callback
        else:
            self.click = callback

    def on(self, event: str, handler: Callable[..., None]) -> None:
        self.handlers = {event: handler}

    def add_init_script(self, script: str) -> None:
        self.script = script


def listen(frame: FakeFrame, question: str = "Hi", send: str = "#send") -> PageListener:
    """A listener to which the person has just sent `question`."""
    context = FakeContext()
    listener = PageListener(clock=lambda: frame.now)
    listener.attach(context)  # type: ignore[arg-type]
    assert "__chatSent" in context.script and listener.look() is None
    opened: list[Callable[..., None]] = []
    page = SimpleNamespace(on=lambda event, handler: opened.append(handler))
    context.handlers["page"](page)
    context.click({"frame": frame}, "#sign-in")
    opened[0](page)  # the sign-in led to a new page: that click opens nothing there
    context.click({"frame": frame}, "#launcher")
    before = list(frame.texts)
    frame.texts += [question, frame.reply(question)]
    context.tell({"frame": frame}, {"field": "#text", "send": send, "question": question,
                                    "opened": 1.0, "before": before})
    return listener


def heard(listener: PageListener, frame: FakeFrame) -> PageAnswer:
    for _ in range(100):
        answer = listener.look()
        if answer is not None:
            return answer
        frame.wait_for_timeout(250)
    raise AssertionError("nothing was heard")


def test_the_control_question_goes_where_the_person_typed() -> None:
    frame = FakeFrame(lambda text: f"About {text}: yes.")
    frame.parent_frame = FakeFrame(str)
    answer = heard(listen(frame), frame)
    assert answer.question == CONTROL_QUESTION
    assert answer.answer == f"About {CONTROL_QUESTION}: yes."
    assert (answer.place.frames, answer.place.field, answer.place.send, answer.place.region) == (
        ("#chat-window",), "#text", "#send", "#log")
    assert [click.path for click in answer.place.open] == ["#launcher"]
    assert answer.url == "https://shop.example/help"
    assert frame.actions == ["click"]
    assert frame.regions == [[1, 3]]  # the blocks of the two questions


def test_enter_is_pressed_and_another_question_is_asked_after_the_same_one() -> None:
    frame = FakeFrame(lambda text: f"About {text}: yes.", tag="input")
    answer = heard(listen(frame, CONTROL_QUESTION, send="enter"), frame)
    assert answer.question == OTHER_CONTROL_QUESTION
    assert frame.actions == ["press Enter"]


def test_a_box_that_cuts_the_question_or_is_gone_stops_there() -> None:
    frame = FakeFrame(lambda text: "Yes.", limit=5)
    with pytest.raises(PageChatError, match="did not take the whole question"):
        heard(listen(frame), frame)
    frame = FakeFrame(lambda text: "Yes.")
    frame.gone = {"#send"}
    with pytest.raises(PageChatError, match="the button that sends a message is no longer"):
        heard(listen(frame), frame)
    assert frame.actions == []


def test_a_browser_error_while_typing_is_said_in_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    frame = FakeFrame(lambda text: "Yes.")

    def broken(self: FakeElement, text: str, timeout: int) -> None:
        raise FakeError("Timeout 10000ms exceeded.\nCall log: ...")

    monkeypatch.setattr(FakeElement, "fill", broken)
    with pytest.raises(PageChatError, match=r"type into the chat: Timeout 10000ms ex\S+$"):
        heard(listen(frame), frame)


def test_text_that_opened_another_page_was_no_message() -> None:
    frame = FakeFrame(lambda text: "Welcome back")
    listener = listen(frame, "ana")
    assert listener.heard_message
    frame.opened = 2.0  # a sign-in
    assert listener.look() is None and not listener.heard_message
    assert frame.actions == []


def test_a_message_with_no_answer_is_forgotten() -> None:
    frame = FakeFrame(lambda text: "Ana is typing...")
    listener = listen(frame)
    frame.now = 61
    assert listener.look() is None and not listener.heard_message


def test_the_message_list_is_the_whole_page_when_the_first_message_scrolled_away() -> None:
    frame = FakeFrame(lambda text: f"You asked: {text} We are open.")
    listener = listen(frame)
    send = frame.sent

    def rebuilt(how: str) -> None:
        send(how)
        frame.texts = frame.texts[-2:]

    frame.sent = rebuilt  # type: ignore[method-assign]
    assert heard(listener, frame).place.region == ""
