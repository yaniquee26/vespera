"""`vespera test --curl FILE`: a bot from a request copied as cURL, with {PROMPT} in its body."""

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from vespera import cli
from vespera.config import TargetConfig, env_names, expand_env, load_config, looks_secret
from vespera.curl import CurlError, CurlRequest, json_body, parse_curl, prompt_path
from vespera.providers import HttpProvider, put
from vespera.services import detect, targets
from vespera.services.errors import MissingApiKey, ServiceError

runner = CliRunner()
URL = "http://127.0.0.1:9/api/chat"

BASH = """curl 'http://127.0.0.1:9/api/chat' \\
  -H 'Accept: */*' \\
  -H 'Content-Type: application/json' \\
  -H 'sec-ch-ua: "Chromium"' \\
  -H 'X-Client: web' \\
  --data-raw '{"session":"s1","input":{"text":"{PROMPT}"},"lang":"ro"}' \\
  --compressed"""

CMD = (
    'curl ^"http://127.0.0.1:9/api/chat^" ^\n'
    '  -H ^"Content-Type: application/json^" ^\n'
    '  --data-raw ^"^{^\\^"message^\\^":^\\^"{PROMPT}^\\^"^}^"'
)


# ------------------------------------------------------------------ parsing


def test_bash_copy_is_read() -> None:
    request = parse_curl(BASH)
    assert request.url == URL
    assert request.method == "POST"
    assert request.headers["X-Client"] == "web"
    assert json.loads(request.body or "")["input"] == {"text": "{PROMPT}"}


def test_windows_cmd_copy_is_read() -> None:
    request = parse_curl(CMD)
    assert request.url == URL
    assert json.loads(request.body or "") == {"message": "{PROMPT}"}


def test_ansi_c_body_from_chrome() -> None:
    text = "curl 'http://h/x' --data-raw $'{\"m\":\"{PROMPT}\",\"t\":\"it\\'s\\n\\u0103\\x41\\q\"}'"
    assert parse_curl(text).body == '{"m":"{PROMPT}","t":"it\'s\năA\\q"}'


def test_ansi_c_bad_escape_and_trailing_backslash_stay() -> None:
    request = parse_curl("curl http://h/x -d $'{\\uZZ}' -H $'A: b\\\\'")
    assert request.body == "{\\uZZ}"
    assert request.headers["A"] == "b\\"
    assert parse_curl("curl http://h/x -d $'x\\\\'").body == "x\\"


def test_options_in_every_spelling() -> None:
    request = parse_curl(
        "curl.exe --url=http://h/x -XPUT -HX-A:1 --header 'B: 2' -b 'sid=$SID' "
        "-A agent -e http://ref --json '{}' -m 5 -s -L -k"
    )
    assert request.url == "http://h/x"
    assert request.method == "PUT"
    assert request.headers == {
        "X-A": "1", "B": "2", "Cookie": "sid=$SID", "User-Agent": "agent",
        "Referer": "http://ref", "Content-Type": "application/json",
    }
    assert request.body == "{}"


def test_get_without_body() -> None:
    assert parse_curl("curl http://h/x").method == "GET"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("wget http://h", "does not start with `curl`"),
        ("", "is empty"),
        ("curl 'http://h", "unmatched quotes"),
        ("curl http://h -H", "has no value"),
        ("curl http://a http://b", "two addresses"),
        ("curl http://h -F a=b", "form upload"),
        ("curl http://h -u me:pw", "user name and password"),
        ("curl http://h -H nocolon", "without a name"),
        ("curl http://h --frobnicate", "does not know the cURL option --frobnicate"),
        ("curl -H 'A: b'", "no address"),
        ("curl http://h -d a -d b", "more than one body"),
        ("curl http://h -d @body.json", "read from a file"),
    ],
)
def test_refusals(text: str, words: str) -> None:
    with pytest.raises(CurlError, match=words):
        parse_curl(text)


def test_prompt_path_walks_objects_and_lists() -> None:
    data = {"messages": [{"role": "user", "content": "{PROMPT}"}], "n": 1}
    assert prompt_path(data) == ["messages.0.content"]
    assert prompt_path("{PROMPT}") == []


@pytest.mark.parametrize(
    ("request_", "words"),
    [
        (CurlRequest("http://h", "GET"), "is GET"),
        (CurlRequest("http://h", "POST"), "has no body"),
        (CurlRequest("http://h", "POST", body="a=b"), "not JSON"),
        (CurlRequest("http://h", "POST", body="[1]"), "not a JSON object"),
        (CurlRequest("http://h", "POST", body='{"m": "hi"}'), "no field that looks like"),
        (CurlRequest("http://h", "POST", body='{"m": "Q: {PROMPT}"}'), "inside a longer text"),
        (CurlRequest("http://h", "POST", body='{"a": "{PROMPT}", "b": "{PROMPT}"}'),
         "more than once"),
    ],
)
def test_body_refusals(request_: CurlRequest, words: str) -> None:
    with pytest.raises(CurlError, match=words):
        json_body(request_)


def test_put_steps_into_existing_lists() -> None:
    body: dict[str, Any] = {"messages": [{"content": "{PROMPT}"}], "tags": ["a"]}
    put(body, "messages.0.content", "hi")
    put(body, "tags.0", "b")
    assert body == {"messages": [{"content": "hi"}], "tags": ["b"]}
    for path in ("messages.5.content", "tags.0.x", "messages.x"):
        with pytest.raises(ValueError):
            put(body, path, "x")


# ------------------------------------------------------------------ settings


def test_env_references() -> None:
    assert env_names("Bearer $KEY and ${OTHER_1}, not $lower") == ["KEY", "OTHER_1"]
    assert expand_env("Bearer ${KEY}", {"KEY": "k"}) == "Bearer k"
    with pytest.raises(KeyError):
        expand_env("$GONE", {})
    assert looks_secret("X-Api-Key") and looks_secret("Cookie") and not looks_secret("Accept")


def test_secret_header_needs_a_variable() -> None:
    with pytest.raises(ValidationError, match="holds a key or a login"):
        TargetConfig(type="http", url=URL, reply_field="a", headers={"Authorization": "Bearer x"})
    TargetConfig(type="http", url=URL, reply_field="a", headers={"Authorization": "Bearer $K"})
    with pytest.raises(ValidationError, match="only for type http"):
        TargetConfig(type="ollama", model="m", headers={"A": "b"})


def test_provider_gets_headers_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def provider(url: str, **options: Any) -> HttpProvider:
        seen.update(options, url=url)
        return HttpProvider(url, **options)

    monkeypatch.setattr(targets, "HttpProvider", provider)
    target = TargetConfig(
        type="http", url="http://h/x?key=$BOT_KEY", reply_field="a",
        headers={"X-Api-Key": "$BOT_KEY", "X-Client": "web"},
    )
    with pytest.raises(MissingApiKey, match="BOT_KEY"):
        targets.text_provider(target)
    monkeypatch.setenv("BOT_KEY", "s3cret")
    built = targets.text_provider(target)
    assert seen["url"] == "http://h/x?key=s3cret"
    assert seen["headers"] == {"X-Api-Key": "s3cret", "X-Client": "web"}
    assert built.model == "h/x"


def test_http_provider_sends_its_headers() -> None:
    sent: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"a": "ok"})

    provider = HttpProvider(URL, reply_field="a", headers={"X-Client": "web"}, api_key="k",
                            policy=None)
    provider._client = httpx.Client(transport=httpx.MockTransport(respond),
                                    headers=provider._client.headers)
    provider.generate("", "hi")
    assert sent[0].headers["X-Client"] == "web"
    assert sent[0].headers["Authorization"] == "Bearer k"


def test_preview_shows_header_names_and_dotted_question() -> None:
    target = TargetConfig(
        type="http", url=URL, request_field="input.text", reply_field="a",
        extra_body={"input": {"text": "{PROMPT}"}}, headers={"X-Api-Key": "$BOT_KEY"},
    )
    preview = targets.request_preview(target, "hi", "")
    assert preview["headers"]["X-Api-Key"] == "$BOT_KEY"
    assert preview["body"] == {"input": {"text": "hi"}}
    clash = TargetConfig(type="http", url=URL, request_field="n.x", reply_field="a",
                         extra_body={"n": 1})
    assert targets.request_preview(clash, "hi", "")["body"]["n.x"] == "hi"


# ------------------------------------------------------------------ finding the answer


def use_bot(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        transport = httpx.MockTransport(respond)
        return HttpProvider(url, client=httpx.Client(transport=transport,
                                                     headers=options.get("headers")), **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    return seen


def polite(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if body.get("lang") != "ro" or "text" not in body.get("input", {}):
        return httpx.Response(400, json={"error": "bad body"})
    # the session id comes back as text too: the answer is found by its name, deeper down
    return httpx.Response(
        200, json={"session": body["session"], "data": {"reply": "Îmi pare rău, nu pot ajuta."}}
    )


def test_curl_target_finds_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, polite)
    target, found = detect.curl_target(BASH)
    assert (found.request_field, found.reply_field) == ("input.text", "data.reply")
    assert target.headers == {"Accept": "*/*", "X-Client": "web"}
    assert target.extra_body["session"] == "s1"
    assert json.loads(seen[0].content)["input"]["text"] == detect.PROBE
    assert seen[0].headers["X-Client"] == "web"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("curl http://h/x -d '{\"m\": \"hi\"}'", "no {PROMPT} mark"),
        ("hello there", "neither a cURL command nor a raw HTTP request"),
        (BASH.replace("X-Client: web", "Authorization: Bearer abc"), "Authorization"),
        (BASH.replace("api/chat", "api/chat?api_key=abc"), r"\?api_key="),
    ],
)
def test_curl_target_refusals(text: str, words: str) -> None:
    with pytest.raises(ServiceError, match=words):
        detect.curl_target(text)


@pytest.mark.parametrize(
    ("handler", "words"),
    [
        (lambda r: httpx.Response(500, text="boom"), "answered HTTP 500: boom"),
        (lambda r: httpx.Response(200, text="<html>x</html>"), "its answer was not found"),
        (lambda r: httpx.Response(200, json={"a": "x", "b": "y"}), "its answer was not found"),
    ],
)
def test_curl_target_bad_answers(monkeypatch: pytest.MonkeyPatch, handler: Any,
                                 words: str) -> None:
    use_bot(monkeypatch, handler)
    with pytest.raises(detect.DetectionFailed, match=words):
        detect.curl_target(BASH)


def test_curl_target_with_a_key_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda r: httpx.Response(401))
    text = BASH.replace("X-Client: web", "Authorization: Bearer $BOT_KEY")
    with pytest.raises(MissingApiKey):
        detect.curl_target(text)
    monkeypatch.setenv("BOT_KEY", "s3cret")
    with pytest.raises(detect.DetectionFailed, match="refused the key"):
        detect.curl_target(text)


def test_read_curl_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    Path("req.txt").write_text("﻿curl http://h", encoding="utf-8")
    assert detect.read_curl("req.txt") == "curl http://h"
    assert detect.read_curl("curl http://x") == "curl http://x"
    monkeypatch.setattr("sys.stdin", io.StringIO("curl http://in"))
    assert detect.read_curl("-") == "curl http://in"
    with pytest.raises(ServiceError, match="cannot read the request file"):
        detect.read_curl("missing.txt")


def test_a_file_named_curl_is_read_as_a_file() -> None:
    Path("curl.txt").write_text("curl http://in-file", encoding="utf-8")
    assert detect.read_curl("curl.txt") == "curl http://in-file"
    assert detect.read_curl("curl.exe http://x") == "curl.exe http://x"


# ------------------------------------------------------------------ commands


def test_test_command_runs_a_copied_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, polite)
    Path("request.txt").write_text(BASH, encoding="utf-8")
    result = runner.invoke(cli.app, ["test", "--curl", "request.txt", "--repeats", "1",
                                     "--limit", "2"])
    assert result.exit_code == 0, result.output
    assert "Reading the copied request ..." in result.output
    assert 'The question goes in "input.text", the answer comes back in "data.reply".' in (
        result.output
    )
    assert "To keep this bot for next time: vespera test --curl request.txt --save" in result.output
    asked = [json.loads(request.content) for request in seen[1:]]
    assert all(body["session"] == "s1" and body["lang"] == "ro" for body in asked)
    assert all(body["input"]["text"] != "{PROMPT}" for body in asked)
    assert all(request.headers["X-Client"] == "web" for request in seen)


def test_test_command_refusals(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, polite)
    both = runner.invoke(cli.app, ["test", URL, "--curl", BASH])
    assert both.exit_code == 1 and "not both" in both.output
    agent = runner.invoke(cli.app, ["test", "--curl", BASH, "--mode", "agent"])
    assert agent.exit_code == 1 and "agent mode needs" in agent.output


def test_init_saves_a_copied_request(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, polite)
    text = BASH.replace("X-Client: web", "X-Api-Key: $BOT_KEY")
    monkeypatch.setenv("BOT_KEY", "s3cret")
    Path("request.txt").write_text(text, encoding="utf-8")
    result = runner.invoke(cli.app, ["init", "--curl", "request.txt"])
    assert result.exit_code == 0, result.output
    assert "Keys are read from: BOT_KEY" in result.output
    saved = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "s3cret" not in saved
    raw = yaml.safe_load(saved)["target"]
    assert raw["headers"] == {"Accept": "*/*", "X-Api-Key": "$BOT_KEY"}
    assert raw["extra_body"]["input"] == {"text": "{PROMPT}"}
    project = load_config(Path("vespera.yaml"))
    assert project.target.request_field == "input.text"
    both = runner.invoke(cli.app, ["init", "--curl", "request.txt", "--url", URL, "--force"])
    assert both.exit_code == 1 and "not both" in both.output


def test_an_empty_file_says_so() -> None:
    with pytest.raises(CurlError, match="is empty"):
        parse_curl("   \n")
