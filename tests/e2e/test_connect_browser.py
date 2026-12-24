"""`vespera connect` with a real browser: a local site with a chat widget, a person (played by
`act`) sends one message, and Vespera finds the request that carried it.

Run with the other browser tests: pytest tests/e2e -m e2e --no-cov [--browser-channel msedge]
"""

import base64
import hashlib
import json
import os
import socketserver
import threading
import time
from collections.abc import Callable, Iterator

import pytest
import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from playwright.sync_api import Page
from tests.e2e.conftest import free_port

from vespera.config import LOGIN_PREFIX
from vespera.providers import http_client
from vespera.services import connect as connect_module
from vespera.services import detect
from vespera.services.connect import connect
from vespera.services.errors import ServiceError

pytestmark = pytest.mark.e2e

PAGE = """<!doctype html><html><head><meta name="csrf" content="t0k"></head><body>
<div id="log"></div><input id="text"><button id="send">Send</button>
<script>
const mode = "{mode}";
const log = (who, text) => {{
  const line = document.createElement("p"); line.className = who; line.textContent = text;
  document.getElementById("log").append(line);
}};
fetch("/api/track", {{method: "POST", headers: {{"Content-Type": "application/json"}},
  body: JSON.stringify({{event: "open", page: location.pathname}})}});
document.getElementById("send").onclick = async () => {{
  const text = document.getElementById("text").value;
  log("me", text);
  if (mode === "socket") {{
    const port = new URLSearchParams(location.search).get("ws");
    const socket = new WebSocket(`ws://127.0.0.1:${{port}}/ws`);
    socket.onopen = () => socket.send(JSON.stringify({{text}}));
    socket.onmessage = (event) => log("bot", JSON.parse(event.data).text);
    return;
  }}
  const answer = await fetch(mode === "stream" ? "/api/stream" : "/api/chat", {{
    method: "POST",
    headers: {{"Content-Type": "application/json",
              "X-CSRF-Token": document.querySelector("meta[name=csrf]").content}},
    body: JSON.stringify({{message: text, visitor: "web"}}),
  }});
  if (mode === "stream") {{
    const reader = answer.body.getReader(); let all = "";
    for (;;) {{ const part = await reader.read(); if (part.done) break;
               all += new TextDecoder().decode(part.value); }}
    log("bot", all.trim().split("\\n").filter(Boolean).pop());
  }} else {{
    log("bot", (await answer.json()).data.reply);
  }}
}};
</script></body></html>"""


def site() -> FastAPI:
    """A shop with a chat widget behind a sign-in: the page sets the session cookie, the chat
    wants it and the CSRF token from the page."""
    app = FastAPI()

    @app.get("/help/{mode}", response_class=HTMLResponse)
    def page(mode: str) -> HTMLResponse:
        response = HTMLResponse(PAGE.format(mode=mode))
        response.set_cookie("sid", "abc123", httponly=True)
        return response

    @app.post("/api/track")
    def track() -> dict[str, bool]:
        return {"ok": True}

    def signed_in(request: Request) -> bool:
        return (request.cookies.get("sid") == "abc123"
                and request.headers.get("x-csrf-token") == "t0k")

    @app.post("/api/chat")
    async def chat(request: Request) -> JSONResponse:
        if not signed_in(request):
            return JSONResponse({"detail": "sign in first"}, status_code=401)
        question = (await request.json())["message"]
        return JSONResponse({"data": {"reply": f"Happy to help with: {question}"}})

    @app.post("/api/stream")
    async def stream(request: Request) -> StreamingResponse:
        if not signed_in(request):
            return StreamingResponse(iter(["data: {}\n\n"]), status_code=401)
        question = (await request.json())["message"]

        def events() -> Iterator[str]:
            for text in ("Happy", f"Happy to help with: {question}"):
                yield f"data: {json.dumps({'type': 'content', 'text': text})}\n\n"
                time.sleep(0.05)

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.websocket("/ws")
    async def socket(websocket: WebSocket) -> None:
        await websocket.accept()
        message = await websocket.receive_json()
        await websocket.send_json({"text": f"Happy to help with: {message['text']}"})

    return app


@pytest.fixture
def shop() -> Iterator[str]:
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(site(), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the shop did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(autouse=True)
def no_console_errors() -> None:
    """These tests open their own browser, through Vespera, not pytest-playwright's page."""


@pytest.fixture(autouse=True)
def real_probe(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The one check message goes to the local shop for real; sign-ins stay in this test."""
    monkeypatch.setattr(detect, "new_client",
                        lambda timeout, headers: http_client(timeout=timeout, headers=headers))
    monkeypatch.setattr(connect_module, "keep_in_memory", monkeypatch.setenv)
    yield
    for name in [name for name in os.environ if name.startswith(LOGIN_PREFIX)]:
        monkeypatch.delenv(name)


def person(message: str, then: Callable[[Page], None] | None = None) -> Callable[[Page], None]:
    def act(page: Page) -> None:
        page.fill("#text", message)
        page.click("#send")
        if then is not None:
            then(page)

    return act


@pytest.mark.parametrize("mode", ["json", "stream"])
def test_connect_finds_the_chat_request_the_person_sent(shop: str, mode: str) -> None:
    connected = connect(f"{shop}/help/{mode}", minutes=1, act=person("Hello"), headless=True)
    path = "/api/stream" if mode == "stream" else "/api/chat"
    assert connected.chat == f"{shop}{path}"
    target = connected.target
    assert target.request_field == "message"
    assert target.reply_field == ("text" if mode == "stream" else "data.reply")
    assert target.extra_body == {"message": "Hello", "visitor": "web"}
    assert set(connected.login) == {"cookie", "x-csrf-token"}
    assert target.headers["cookie"] == "$VESPERA_LOGIN_COOKIE"
    assert "abc123" not in json.dumps(target.model_dump())
    assert os.environ["VESPERA_LOGIN_COOKIE"] == "sid=abc123"


class Handshake(socketserver.BaseRequestHandler):
    """Accepts a WebSocket and reads what comes: enough for the browser to send its frames."""

    def handle(self) -> None:
        request = self.request.recv(4096).decode("latin-1")
        key = next(line.split(":", 1)[1].strip() for line in request.split("\r\n")
                   if line.lower().startswith("sec-websocket-key:"))
        accept = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.request.sendall(
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        self.request.settimeout(5)
        try:
            while self.request.recv(4096):
                pass
        except OSError:
            pass


def test_a_websocket_chat_is_named_when_the_window_closes(shop: str) -> None:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handshake)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def close_soon(page: Page) -> None:
        page.wait_for_timeout(800)
        page.close()

    try:
        with pytest.raises(ServiceError) as raised:
            connect(f"{shop}/help/socket?ws={port}", minutes=1,
                    act=person("Hello", close_soon), headless=True)
    finally:
        server.shutdown()
    assert "over a WebSocket (ws://127.0.0.1:" in str(raised.value)


def test_a_window_closed_right_after_the_answer_still_counts(shop: str) -> None:
    def close_at_once(page: Page) -> None:
        page.wait_for_selector("p.bot")
        page.close()

    connected = connect(f"{shop}/help/json", minutes=1, act=person("Hi", close_at_once),
                        headless=True)
    assert connected.chat == f"{shop}/api/chat"
