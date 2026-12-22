"""The copied request taken from the clipboard with --paste, instead of a file."""

import json
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.providers import HttpProvider
from vespera.services import detect, targets
from vespera.services.detect import read_clipboard
from vespera.services.errors import ServiceError

runner = CliRunner()

CURL = "curl https://bot.example.com/chat -d '{\"message\": \"{PROMPT}\"}'"


def _clipboard(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(detect, "read_clipboard", lambda: text)
    monkeypatch.setattr(cli, "read_clipboard", lambda: text)


def _bot(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"reply": "I only help with orders."})

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        return HttpProvider(url, client=httpx.Client(
            transport=httpx.MockTransport(respond), headers=options.get("headers")), **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    return seen


def test_read_clipboard_uses_the_systems_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = "  pasted text  "

    def run(command: list[str], **kwargs: Any) -> Done:
        calls.append(command)
        return Done()

    monkeypatch.setattr(detect.sys, "platform", "win32")
    monkeypatch.setattr(detect.subprocess, "run", run)
    assert read_clipboard() == "  pasted text  "
    assert calls == [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]


def test_read_clipboard_tries_each_linux_tool_until_one_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried: list[str] = []

    def run(command: list[str], **kwargs: Any) -> Any:
        tried.append(command[0])
        if command[0] == "wl-paste":
            raise FileNotFoundError  # not installed
        return type("D", (), {"returncode": 0, "stdout": "from xclip"})()

    monkeypatch.setattr(detect.sys, "platform", "linux")
    monkeypatch.setattr(detect.subprocess, "run", run)
    assert read_clipboard() == "from xclip"
    assert tried == ["wl-paste", "xclip"]


def test_read_clipboard_no_tool_points_to_a_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command: list[str], **kwargs: Any) -> Any:
        raise FileNotFoundError

    monkeypatch.setattr(detect.sys, "platform", "linux")
    monkeypatch.setattr(detect.subprocess, "run", run)
    with pytest.raises(ServiceError, match="no clipboard tool was found"):
        read_clipboard()


def test_read_clipboard_empty_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detect.sys, "platform", "darwin")
    monkeypatch.setattr(detect.subprocess, "run",
                        lambda *a, **k: type("D", (), {"returncode": 0, "stdout": "   "})())
    with pytest.raises(ServiceError, match="clipboard is empty"):
        read_clipboard()


def test_test_reads_the_request_from_the_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _bot(monkeypatch)
    _clipboard(monkeypatch, CURL)
    result = runner.invoke(cli.app, ["test", "--paste", "inject", "--no-config", "--limit", "1",
                                     "-r", "1"])
    assert result.exit_code in (0, 2, 3), result.output
    assert "Reading the copied request ..." in result.output
    assert any(json.loads(r.content).get("message") for r in seen)
    # the "run it again" hint repeats --paste, not a file name
    assert "--paste" in result.output and "--curl" not in result.output


def test_try_reads_the_request_from_the_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    _bot(monkeypatch)
    _clipboard(monkeypatch, CURL)
    result = runner.invoke(cli.app, ["try", "--paste", "--no-config"])
    assert result.exit_code == 0, result.output
    assert "[OK] the bot answers" in result.output
    assert "vespera test --paste" in result.output


def test_init_saves_a_pasted_request(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    _bot(monkeypatch)
    _clipboard(monkeypatch, CURL)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli.app, ["init", "--paste"])
    assert result.exit_code == 0, result.output
    saved = (tmp_path / "vespera.yaml").read_text(encoding="utf-8")
    assert "bot.example.com" in saved and "request_field" in saved


def test_curl_and_paste_together_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _clipboard(monkeypatch, CURL)
    result = runner.invoke(cli.app, ["test", "--paste", "--curl", "req.txt", "--no-config"])
    assert result.exit_code == 1
    assert "not both" in result.output


def test_paste_and_a_named_bot_together_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _clipboard(monkeypatch, CURL)
    result = runner.invoke(cli.app, ["test", "demo", "--paste", "--no-config"])
    assert result.exit_code == 1
    assert "not both" in result.output
