"""A bot that lists the tools it called is connected with that list found by itself."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from vespera import cli
from vespera.services import detect

runner = CliRunner()
URL = "http://127.0.0.1:9/chat"


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"answer": "Hi", "actions": []}, "actions"),
        ({"answer": "Hi", "tool_calls": [{"name": "lookup", "arguments": {}}]}, "tool_calls"),
        ({"answer": "Hi", "meta": {"tools_used": []}}, "meta.tools_used"),
        ({"answer": "Hi", "actions": "none"}, None),
        ({"answer": "Hi", "actions": [{"weird": 1}]}, None),
        ({"answer": "Hi", "meta": "x"}, None),
        (["not", "an", "object"], None),
    ],
)
def test_find_actions_field(data: Any, field: str | None) -> None:
    assert detect.find_actions_field(data) == field


def bank_like(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "message" not in body:
        return httpx.Response(422, json={"detail": [{"loc": ["body", "message"],
                                                     "type": "missing"}]})
    return httpx.Response(200, json={"answer": "Bună ziua! Cu ce vă pot ajuta?", "actions": []})


@pytest.fixture
def bot(monkeypatch: pytest.MonkeyPatch) -> None:
    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(bank_like))

    monkeypatch.setattr(detect, "new_client", client)


@pytest.mark.usefixtures("bot")
def test_address_finds_the_actions() -> None:
    target, found = detect.address_target(URL, None)
    assert found.actions_field == "actions"
    assert target.actions_field == "actions"


@pytest.mark.usefixtures("bot")
def test_curl_finds_the_actions() -> None:
    target, found = detect.curl_target(f"curl {URL} -d '{{\"message\": \"{{PROMPT}}\"}}'")
    assert (target.actions_field, found.actions_field) == ("actions", "actions")


@pytest.mark.usefixtures("bot")
@pytest.mark.parametrize("how", [["--url", URL], ["--curl", "request.txt"]])
def test_init_saves_the_actions(how: list[str]) -> None:
    Path("request.txt").write_text(f"curl {URL} -d '{{\"message\": \"{{PROMPT}}\"}}'",
                                   encoding="utf-8")
    result = runner.invoke(cli.app, ["init", *how])
    assert result.exit_code == 0, result.output
    assert 'The bot lists the tools it called in "actions"' in result.output
    saved = yaml.safe_load(Path("vespera.yaml").read_text(encoding="utf-8"))["target"]
    assert saved["actions_field"] == "actions"


@pytest.mark.usefixtures("bot")
def test_wizard_saves_the_actions() -> None:
    answers = "\n".join(["1", URL, "", "3", "y", "10"]) + "\n"
    result = runner.invoke(cli.app, ["init", "--interactive"], input=answers)
    assert result.exit_code == 0, result.output
    saved = yaml.safe_load(Path("vespera.yaml").read_text(encoding="utf-8"))["target"]
    assert saved["actions_field"] == "actions"
