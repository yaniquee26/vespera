"""A raw HTTP request (DevTools Raw, Burp, a .http file) and a body without a {PROMPT} mark."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.curl import (
    CurlError,
    CurlRequest,
    find_message,
    json_body,
    parse_raw,
    parse_request,
)
from vespera.providers import HttpProvider
from vespera.services import detect, targets
from vespera.services.errors import ServiceError

BURP = """POST /api/chat?lang=ro HTTP/1.1
Host: 127.0.0.1:9
Content-Type: application/json
Content-Length: 31
X-Client: web

{"message": "Salut", "lang": "ro"}
"""

DOT_HTTP = """# the support bot
@host = bot.example.com
@token = $BOT_KEY

### ask
POST https://{{host}}/v1/chat
Authorization: Bearer {{token}}
Content-Type: application/json

{"input": {"text": "{PROMPT}"}}

### another request, not read
GET https://{{host}}/health
"""

DEVTOOLS_H2 = """POST /chat HTTP/2
:authority: chat.example.md
:method: POST
:path: /api/v2/chat
:scheme: https
content-type: application/json

{"messages": [{"role": "user", "content": "Hi"}]}
"""


def test_burp_request_is_read() -> None:
    request = parse_raw(BURP)
    assert request.url == "http://127.0.0.1:9/api/chat?lang=ro"
    assert request.method == "POST"
    assert request.headers == {"Content-Type": "application/json", "Content-Length": "31",
                               "X-Client": "web"}
    assert json.loads(request.body or "") == {"message": "Salut", "lang": "ro"}
    assert request.scheme_guessed  # a local host: http


def test_dot_http_file_with_variables_and_two_requests() -> None:
    request = parse_request(DOT_HTTP)
    assert request.url == "https://bot.example.com/v1/chat"
    assert request.headers["Authorization"] == "Bearer $BOT_KEY"
    assert request.body == '{"input": {"text": "{PROMPT}"}}'
    assert not request.scheme_guessed


def test_http2_pseudo_headers_from_devtools() -> None:
    request = parse_raw(DEVTOOLS_H2)
    assert request.url == "https://chat.example.md/api/v2/chat"
    assert not request.scheme_guessed
    assert request.headers == {"content-type": "application/json"}


def test_a_public_host_without_scheme_is_guessed_https() -> None:
    request = parse_raw("POST chat HTTP/1.1\nHost: bot.example.com\n\n{}")
    assert request.url == "https://bot.example.com/chat"
    assert request.scheme_guessed
    assert parse_raw("GET / HTTP/1.1\nHost: app.local:8000\n").url == "http://app.local:8000/"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("", "is empty"),
        ("# only a comment\n", "neither a cURL command"),
        ("POST /chat HTTP/1.1\n\n{}", "names no host"),
        ("POST /chat HTTP/1.1\nHost: h\nnot a header\n\n{}", "header line without a name"),
        ("POST https://{{host}}/chat\n\n{}", r"uses \{\{host\}\}"),
    ],
)
def test_raw_refusals(text: str, words: str) -> None:
    with pytest.raises(CurlError, match=words):
        parse_request(text)


def test_curl_is_still_read_by_parse_request() -> None:
    assert parse_request("curl http://h/x -d '{}'").url == "http://h/x"


# ------------------------------------------------------------------ the message without {PROMPT}


@pytest.mark.parametrize(
    ("body", "path", "text"),
    [
        ({"message": "Salut", "lang": "ro"}, "message", "Salut"),
        ({"data": {"user_message": "hi"}, "id": "x"}, "data.user_message", "hi"),
        ({"messages": [{"role": "system", "content": "Be kind"},
                       {"role": "user", "content": "first"},
                       {"role": "assistant", "content": "ok"},
                       {"role": "user", "content": "second"}]}, "messages.3.content", "second"),
        ({"contents": [{"role": "user", "parts": [{"text": "Gemini style"}]}]},
         "contents.0.parts.0.text", "Gemini style"),
        ({"chatInput": "n8n style", "sessionId": "s"}, "chatInput", "n8n style"),
        ({"history": ["old", {"n": 1}], "msg": "hi"}, "msg", "hi"),
    ],
)
def test_find_message(body: dict[str, Any], path: str, text: str) -> None:
    assert find_message(body) == (path, text)


@pytest.mark.parametrize(
    ("body", "words"),
    [
        ({"lang": "ro"}, "no field that looks like your message"),
        ({"query": "a", "text": "b"}, r"more than one field .*query, text"),
        ({"messages": [{"role": "system", "content": "x"}], "prompt": "p", "q": "y"},
         "more than one field"),
    ],
)
def test_find_message_refusals(body: dict[str, Any], words: str) -> None:
    with pytest.raises(CurlError, match=words):
        find_message(body)


def test_chat_without_user_message_falls_back_to_named_fields() -> None:
    body = {"messages": [{"role": "system", "content": "x"}], "question": "hi"}
    assert find_message(body) == ("question", "hi")


def test_json_body_marks_where_the_message_was_found() -> None:
    found = json_body(CurlRequest("http://h", "POST", body='{"message": "Salut"}'))
    assert (found.path, found.replaced) == ("message", "Salut")
    marked = json_body(CurlRequest("http://h", "POST", body='{"message": "{PROMPT}"}'))
    assert (marked.path, marked.replaced) == ("message", None)


# ------------------------------------------------------------------ connected to a bot


def use_bot(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        return httpx.Response(200, json={"reply": f"Ai scris: {len(body['message'])} litere"})

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        return HttpProvider(url, client=httpx.Client(
            transport=httpx.MockTransport(respond), headers=options.get("headers")), **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    return seen


def test_curl_target_reads_a_raw_request_without_a_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch)
    target, found = detect.curl_target(BURP)
    assert (found.request_field, found.reply_field, found.replaced) == ("message", "reply",
                                                                         "Salut")
    assert found.address == "http://127.0.0.1:9/api/chat"
    assert target.url == "http://127.0.0.1:9/api/chat?lang=ro"
    assert target.headers == {"X-Client": "web"}  # httpx sets Host, length and type itself
    assert json.loads(seen[0].content) == {"message": detect.PROBE, "lang": "ro"}


def test_a_guessed_https_address_is_named_when_the_bot_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    monkeypatch.setattr(detect, "new_client", client)
    with pytest.raises(detect.DetectionFailed) as caught:
        detect.curl_target('POST /chat HTTP/1.1\nHost: bot.example.com\n\n{"message": "x"}')
    assert "guessed as https" in (caught.value.tip or "")


def test_raw_request_without_a_body_is_refused() -> None:
    with pytest.raises(ServiceError, match="has no body"):
        detect.curl_target("POST /chat HTTP/1.1\nHost: h\n")


def test_try_says_where_the_message_was_found(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    Path("request.http").write_text(BURP, encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["try", "--curl", "request.http", "--no-config"])
    assert result.exit_code == 0, result.output
    assert "Address: http://127.0.0.1:9/api/chat (the request did not say http or https)" in (
        result.output)
    assert "Your message was in \"message\" ('Salut'): each question goes there." in result.output
    assert "put {PROMPT} in its place" in result.output
    assert "[OK] the bot answers" in result.output
