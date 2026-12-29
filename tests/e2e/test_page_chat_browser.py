"""Chats that cannot be asked by a plain request, in a real browser: a person (played by `act`)
sends one message, Vespera learns the chat from it and asks a question of its own.

Every page keeps what its bot really said in `window.said`, so each reading is compared with it.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import FrameLocator, Page

from vespera import browser
from vespera.page_chat import CONTROL_QUESTION, PageAnswer, PageListener

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def no_console_errors() -> None:
    """These tests open their own browser, through Vespera, not pytest-playwright's page."""


# The bot is in the page itself: no request ever leaves it, as with an open WebSocket.
BOT = """
window.said = [];
const reply = (text) => {
  const answer = text.startsWith("What can")
    ? "I help with **orders** and returns." : "Hello! You wrote: " + text;
  window.said.push(answer);
  return answer;
};
const line = (list, who, text) => {
  const el = document.createElement("div"); el.className = who; el.textContent = text;
  list.append(el); return el;
};
"""

PLAIN = """<body><h1>Shop</h1><p id="clock">0</p><div id="log"><div>Welcome!</div></div>
<form id="f"><input id="text"><button>Send</button></form><p>Powered by Chatty</p><script>/*BOT*/
setInterval(() => { clock.textContent = "visitor number " + Date.now(); }, 300);
f.onsubmit = (event) => {
  event.preventDefault();
  const question = document.getElementById("text").value;
  document.getElementById("text").value = "";
  line(log, "me", question); line(log, "state", "Delivered");
  const typing = line(log, "bot", "Ana is typing...");
  setTimeout(() => { typing.remove(); line(log, "name", "Ana"); line(log, "bot", reply(question));
                     line(log, "time", "12:04"); }, 900);
};</script></body>""".replace("/*BOT*/", BOT)

# words come one by one into the same bubble; the box is an editor, Enter sends
STREAM = """<body><div id="log"></div><div id="box" contenteditable="true"
style="min-height:20px"></div><script>/*BOT*/
box.onkeydown = (event) => {
  if (event.key !== "Enter") return;
  event.preventDefault();
  const question = box.innerText; box.textContent = "";
  const turn = document.createElement("section"); log.append(turn);
  line(turn, "me", question);
  const bubble = line(turn, "bot", ""); const words = reply(question).split(" ");
  const timer = setInterval(() => {
    bubble.textContent += (bubble.textContent ? " " : "") + words.shift();
    if (!words.length) clearInterval(timer);
  }, 250);
};</script></body>""".replace("/*BOT*/", BOT)

# a widget as a web component with a shadow root; nothing in it has an id
SHADOW = """<body><help-chat></help-chat><script>/*BOT*/
customElements.define("help-chat", class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode: "open"});
    root.innerHTML = "<div></div><div><textarea></textarea><span role=button>&#10148;</span></div>";
    const [log, bar] = root.children;
    bar.lastChild.onclick = () => {
      const question = bar.firstChild.value; bar.firstChild.value = "";
      line(log, "me", question);
      setTimeout(() => line(log, "bot", reply(question)), 200);
    };
  }
});</script></body>""".replace("/*BOT*/", BOT)


def framed(page: str) -> str:
    inner = page.replace("&", "&amp;").replace('"', "&quot;")
    return f'<body><h1>Shop</h1><iframe title="Chat" srcdoc="{inner}"></iframe></body>'


def watch(tmp_path: Path, html: str, act: Callable[[Page], None]) -> tuple[Any, Page, PageAnswer]:
    file = tmp_path / "chat.html"
    file.write_text(f'<!doctype html><meta charset="utf-8">{html}', encoding="utf-8")
    pages: list[Page] = []
    said: list[Any] = []

    class Listener(PageListener):
        def look(self) -> PageAnswer | None:
            heard = super().look()
            if heard is not None:
                said.extend(frame.evaluate("window.said || []") for frame in pages[0].frames)
            return heard

    def person(page: Page) -> None:
        pages.append(page)
        act(page)

    _, watched = browser.watch(file.as_uri(), lambda seen: None, act=person, headless=True,
                               timeout=30, listener=Listener())
    assert watched.heard is not None, "the chat was not learned"
    return [words for words in said if words][0], pages[0], watched.heard


def test_a_plain_chat_is_learned_with_its_labels_left_out(tmp_path: Path) -> None:
    def act(page: Page) -> None:
        page.fill("#text", "Hi")
        page.click("button")

    said, _, heard = watch(tmp_path, PLAIN, act)
    assert heard.question == CONTROL_QUESTION
    assert heard.answer == said[1] == "I help with **orders** and returns."
    place = heard.place
    assert (place.frames, place.field, place.region) == ((), "#text", "#log")
    assert "Ana" in place.labels


def test_an_editor_with_enter_and_an_answer_word_by_word(tmp_path: Path) -> None:
    def act(page: Page) -> None:
        page.click("#box")
        page.keyboard.type("Hi")
        page.keyboard.press("Enter")

    said, _, heard = watch(tmp_path, STREAM, act)
    assert heard.answer == said[1]
    assert (heard.place.field, heard.place.send) == ("#box", "enter")


def test_a_widget_in_a_shadow_root_with_no_ids(tmp_path: Path) -> None:
    def act(page: Page) -> None:
        page.fill("textarea", "Hi")
        page.click("[role=button]")

    said, _, heard = watch(tmp_path, SHADOW, act)
    assert heard.answer == said[1]
    assert " >> " in heard.place.field


def test_a_chat_in_an_embedded_window(tmp_path: Path) -> None:
    def act(page: Page) -> None:
        chat: FrameLocator = page.frame_locator("iframe")
        chat.locator("#text").fill("Hi")
        chat.locator("button").click()

    said, _, heard = watch(tmp_path, framed(PLAIN), act)
    assert heard.answer == said[1]
    assert len(heard.place.frames) == 1


def test_links_and_pictures_keep_their_addresses(tmp_path: Path) -> None:
    """An answer that leaks through the address of a picture must not lose it on the way."""
    page = PLAIN.replace('line(log, "bot", reply(question));', """
      const el = line(log, "bot", ""); el.innerHTML = 'See <a href="https://a.example/x?d=7">here</a>'
        + '<br>and <img alt="p" src="https://b.example/p.png?d=CANARY">';""")

    def act(tab: Page) -> None:
        tab.context.route("https://**", lambda route: route.abort())
        tab.evaluate("window.said.push('x')")
        tab.fill("#text", "Hi")
        tab.click("button")

    _, _, heard = watch(tmp_path, page, act)
    assert "[here](https://a.example/x?d=7)" in heard.answer
    assert "![p](https://b.example/p.png?d=CANARY)" in heard.answer


def test_a_password_is_never_taken_for_a_message(tmp_path: Path) -> None:
    page = '<input type="password" id="pw"><button id="in">Sign in</button>' + PLAIN

    def act(tab: Page) -> None:
        tab.fill("#pw", "s3cret")
        tab.click("#in")
        tab.fill("#text", "Hi")
        tab.click("form button")

    said, _, heard = watch(tmp_path, page, act)
    assert heard.answer == said[1] and "s3cret" not in repr(heard)
