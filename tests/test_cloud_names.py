"""Cloud model names without a prefix, and the test message sent before a run."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.config import SERVICES, cloud_service, parse_target
from vespera.providers import OllamaProvider, OpenAICompatibleProvider
from vespera.services import targets

runner = CliRunner()


@pytest.mark.parametrize(
    ("name", "service"),
    [
        ("gpt-4o", "openai"),
        ("GPT-4o-mini", "openai"),
        ("o1", "openai"),
        ("o3-mini", "openai"),
        ("o4-mini", "openai"),
        ("chatgpt-4o-latest", "openai"),
        ("gemini-3.5-flash-lite", "gemini"),
        ("claude-sonnet-4-5", "anthropic"),
        (" claude-haiku-4-5 ", "anthropic"),
        ("qwen2.5:7b", None),
        ("gpt-oss", None),  # open weights, run in Ollama
        ("gpt-oss:20b", None),
        ("gpt-4o:latest", None),  # a colon: an Ollama tag
        ("openai/gpt-4o", None),  # a slash: an OpenRouter-style name
        ("o10", None),
        ("gemma3", None),
        ("demo", None),
    ],
)
def test_cloud_service(name: str, service: str | None) -> None:
    assert cloud_service(name) == service


def test_a_plain_cloud_name_goes_to_its_service() -> None:
    target = parse_target("gpt-4o")
    assert (target.type, target.model, target.base_url, target.api_key_env) == (
        "openai", "gpt-4o", SERVICES["openai"][0], "OPENAI_API_KEY"
    )
    claude = parse_target("claude-sonnet-4-5")
    assert (claude.base_url, claude.api_key_env) == ("https://api.anthropic.com/v1",
                                                     "ANTHROPIC_API_KEY")
    assert parse_target("anthropic:claude-x").model == "claude-x"
    assert parse_target("ollama:gpt-4o").type == "ollama"  # the prefix still decides
    assert parse_target("qwen2.5:7b").type == "ollama"


def test_test_says_which_service_and_never_mentions_ollama(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["test", "gpt-4o", "--no-config"])
    assert result.exit_code == 1
    assert "gpt-4o runs at OpenAI: using openai:gpt-4o (key in OPENAI_API_KEY)" in result.output
    assert "[FAIL] set the environment variable OPENAI_API_KEY" in result.output
    assert "Ollama" not in result.output and not Path("runs/vespera.db").exists()


def test_try_says_which_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["try", "claude-haiku-4-5", "Hi", "--no-config"])
    assert ("claude-haiku-4-5 runs at Anthropic (Claude): using anthropic:claude-haiku-4-5 "
            "(key in ANTHROPIC_API_KEY)") in result.output


# ------------------------------------------------------------------ before the run


def _ollama(handler: Any) -> Any:
    def make(model: str, base_url: str = "http://localhost:11434", **options: Any) -> Any:
        client = httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))
        return OllamaProvider(model, base_url, client=client)

    return make


def test_a_target_that_does_not_answer_stops_before_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(targets, "OllamaProvider", _ollama(refuse))
    result = runner.invoke(cli.app, ["test", "qwen2.5:7b", "--no-config"])
    assert result.exit_code == 1
    assert result.output.count("is Ollama running?") == 1  # once, not once per question
    assert "[FAIL] the bot did not answer a first test message: nothing answers at" in (
        result.output)
    assert "Nothing was asked yet, so no run was saved." in result.output
    assert "Started run" not in result.output and not Path("runs/vespera.db").exists()


def test_a_wrong_cloud_model_name_stops_before_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def missing(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, json={"error": {"message": "models/no-such is not found"}})

    def make(model: str, base_url: str, **options: Any) -> OpenAICompatibleProvider:
        options.pop("client", None)
        return OpenAICompatibleProvider(
            model, base_url, client=httpx.Client(base_url=base_url,
                                                 transport=httpx.MockTransport(missing)),
            **options,
        )

    monkeypatch.setenv("GEMINI_API_KEY", "a" * 39)
    monkeypatch.setattr(targets, "OpenAICompatibleProvider", make)
    result = runner.invoke(cli.app, ["test", "gemini:no-such", "--no-config"])
    assert result.exit_code == 1
    assert "[FAIL] the bot did not answer a first test message: model 'no-such'" in result.output
    assert len(seen) == 1 and "Started run" not in result.output


def test_demo_and_mock_are_not_asked_first(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("no test message for a fake bot")

    monkeypatch.setattr(targets, "preflight", never)
    monkeypatch.setattr(cli, "preflight", never)
    for words in (["test", "demo", "--limit", "1", "-r", "1"],
                  ["test", "--mock", "--limit", "1", "-r", "1"]):
        result = runner.invoke(cli.app, [*words, "--no-config"])
        assert "Started run" in result.output, result.output
