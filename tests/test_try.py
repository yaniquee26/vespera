"""`vespera try`: one message to a bot, with what went and what came back."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli, cli_output
from vespera.config import ProjectConfig, TargetConfig
from vespera.providers import HttpProvider
from vespera.services import detect, targets

runner = CliRunner()
URL = "http://127.0.0.1:9/chat"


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


def books(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "message" not in body:
        return httpx.Response(422, json={"detail": "message is required"})
    return httpx.Response(200, json={"data": {"answer": f"About books only. You said: "
                                                        f"{body['message'][:5]}"}})


def test_the_demo_sends_nothing_and_answers() -> None:
    result = runner.invoke(cli.app, ["try", "demo", "--no-config"])
    assert result.exit_code == 0, result.output
    assert "Bot: the built-in demo bot" in result.output
    assert "Sent: nothing over the network" in result.output
    assert "[OK] the bot answers. Next: vespera test demo" in result.output


def test_a_bot_by_address_shows_the_request_and_the_answer(
        monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch, books)
    result = runner.invoke(cli.app, ["try", URL, "Salut, ce cărți aveți?", "--no-config"])
    assert result.exit_code == 0, result.output
    assert 'The question goes in "message", the answer comes back in "data.answer"' in (
        result.output)
    assert f"Sent: POST {URL}" in result.output
    assert '{"message": "Salut, ce cărți aveți?"}' in result.output
    assert "Answer (" in result.output and "About books only. You said: Salut" in result.output
    assert f"Next: vespera test {URL}" in result.output
    assert json.loads(seen[-1].content) == {"message": "Salut, ce cărți aveți?"}


def test_a_wrong_reply_field_shows_the_answer_and_where_it_is(
        monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, books)
    Path("vespera.yaml").write_text(
        f"target:\n  type: http\n  url: {URL}\n  request_field: message\n  reply_field: reply\n",
        encoding="utf-8")
    result = runner.invoke(cli.app, ["try"])
    assert result.exit_code == 1
    assert "Using the project file vespera.yaml" in result.output
    assert "[FAIL] no reply found at 'reply'" in result.output
    assert 'The bot sent back: {"data":{"answer":"About books only.' in result.output
    assert 'Tip: the answer seems to be in "data.answer": set reply_field: data.answer in ' \
           "vespera.yaml." in result.output


def test_an_error_status_shows_what_the_bot_said(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda request: httpx.Response(500, json={"detail": "db is down"}))
    Path("vespera.yaml").write_text(
        f"target:\n  type: http\n  url: {URL}\n  reply_field: answer\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["try", "hello"])
    assert result.exit_code == 1
    assert "[FAIL]" in result.output and "500" in result.output
    assert 'The bot sent back: {"detail":"db is down"}' in result.output
    assert "Tip: the answer seems" not in result.output


def test_the_key_never_shows(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, books)
    monkeypatch.setenv("BOT_KEY", "s3cret-value")
    Path("vespera.yaml").write_text(
        f"target:\n  type: http\n  url: {URL}?token=abc\n  request_field: message\n"
        "  reply_field: data.answer\n  api_key_env: BOT_KEY\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["try", "hi"])
    assert result.exit_code == 0, result.output
    assert "Authorization: Bearer •••••••• (from BOT_KEY)" in result.output
    assert "s3cret" not in result.output and "token=abc" not in result.output


def test_a_copied_request(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, books)
    Path("request.txt").write_text(
        f"curl '{URL}' -H 'Content-Type: application/json' "
        "--data-raw '{\"message\":\"{PROMPT}\"}'", encoding="utf-8")
    result = runner.invoke(cli.app, ["try", "--curl", "request.txt", "Hello", "there"])
    assert result.exit_code == 0, result.output
    assert '{"message": "Hello there"}' in result.output
    assert "Next: vespera test --curl request.txt" in result.output


def test_which_word_is_the_bot() -> None:
    saved = ProjectConfig(target=TargetConfig(type="demo"))
    default = cli.TRY_MESSAGE
    assert cli._try_words([], None, None) == (None, default)
    assert cli._try_words(["demo"], saved, None) == ("demo", default)
    assert cli._try_words(["hello"], saved, None) == (None, "hello")
    assert cli._try_words(["hello", "there"], saved, None) == (None, "hello there")
    assert cli._try_words(["gpt-4o", "hi"], None, None) == ("gpt-4o", "hi")
    assert cli._try_words(["gemini:m", "hi", "you"], saved, None) == ("gemini:m", "hi you")
    assert cli._try_words([URL], saved, "req.txt") == (None, URL)
    assert cli_output.short("a " * 300).endswith(" ...")


def test_the_answer_place_is_found_in_a_stream_too() -> None:
    stream = 'data: {"type":"content","text":"Hi"}\n\ndata: {"type":"final","text":"Hi there"}\n\n'
    assert detect.reply_hint(stream, "hello") == "text"
    assert detect.reply_hint('{"out": {"text": "Hi"}}', "hello") == "out.text"
    assert detect.reply_hint("<html>oops</html>", "hello") is None


def test_try_is_a_main_command_and_on_the_start_screen() -> None:
    assert "try" in cli.MAIN_COMMANDS
    start = runner.invoke(cli.app, [])
    assert "vespera try http://localhost:8000/chat" in start.output
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-8")
    saved = runner.invoke(cli.app, [])
    assert "vespera try " in saved.output and "is it connected?" in saved.output


def test_a_placeholder_key_is_a_result_for_the_playground(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K", "ключ")
    target = TargetConfig(type="openai", model="m", base_url="https://api.example.com/v1",
                          api_key_env="K")
    result = targets.try_target(target, "hi")
    assert result.reply is None and result.error is not None and "placeholder" in result.error
