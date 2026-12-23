"""A key that survives a new window, the time left, and a pause the server asked for."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli, cli_output
from vespera.config import key_commands, this_system
from vespera.providers import RequestPolicy
from vespera.services.errors import BadApiKey, MissingApiKey, key_tip
from vespera.services.targets import api_key_from_env, with_env

runner = CliRunner()


# ---------------------------------------------------------------- the key


def test_the_tip_gives_this_window_and_every_new_one() -> None:
    tip = key_tip("GEMINI_API_KEY", "windows")
    assert '$env:GEMINI_API_KEY = "your-key"' in tip
    assert 'setx GEMINI_API_KEY "your-key" (then open a new window)' in tip
    assert "~/.zshrc" in key_tip("K", "mac") and "~/.bashrc" in key_tip("K", "linux")
    assert MissingApiKey("K").tip is not None


def test_a_missing_key_says_how_to_keep_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["test", "gemini:gemini-3.5-flash-lite", "--no-config"])
    assert result.exit_code == 1
    assert "[FAIL] set the environment variable GEMINI_API_KEY" in result.output
    assert "for every new window too:" in result.output


def test_a_placeholder_key_is_refused_without_a_traceback(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "ваш ключ")
    result = runner.invoke(cli.app, ["test", "gemini:gemini-3.5-flash-lite", "--no-config"])
    assert result.exit_code == 1
    assert "[FAIL] the environment variable GEMINI_API_KEY does not hold a usable key" in (
        result.output)
    assert "placeholder" in result.output and "ваш" not in result.output
    assert "Traceback" not in result.output


def test_a_key_with_a_break_inside_is_refused_and_ends_are_trimmed(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K", "ab cd")
    with pytest.raises(BadApiKey, match="space or a line break"):
        api_key_from_env("K")
    monkeypatch.setenv("K", "  abcd\n")
    assert api_key_from_env("K") == "abcd"
    assert with_env("Bearer $K") == "Bearer abcd"
    monkeypatch.setenv("K", "ключ")
    with pytest.raises(BadApiKey):
        with_env("Bearer $K")


def test_doctor_names_a_placeholder_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "ваш ключ")
    result = runner.invoke(cli.app, ["doctor"])
    assert "GEMINI_API_KEY (not a usable key)" in result.output
    Path("vespera.yaml").write_text(
        "target:\n  type: openai\n  model: m\n  base_url: https://api.example.com/v1\n"
        "  api_key_env: GEMINI_API_KEY\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["doctor"])
    assert "GEMINI_API_KEY does not hold a usable key" in result.output


def test_the_wizard_names_both_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["init", "--interactive"], input="3\n3\n\n\n")
    assert result.exit_code == 0, result.output
    now, always = key_commands("GROQ_API_KEY", this_system())
    assert now in result.output and always in result.output


# ---------------------------------------------------------------- the time left


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_no_guess_before_a_few_seconds_of_answers(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()
    progress = cli_output.ShortProgress(live=False, clock=clock)
    progress(1, 10, "a:en", 1, None)  # 10%: the clock starts
    clock.now += 1
    progress(2, 10, "b:en", 1, None)
    assert capsys.readouterr().out == "Asked 1/10\nAsked 2/10\n"


def test_the_time_left_is_measured_on_the_answers_so_far(
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = Clock()
    progress = cli_output.ShortProgress(live=False, clock=clock)
    progress(1, 100, "a:en", 1, None)
    clock.now += 20  # 10 answers in 20 s: 2 s each
    progress(10, 100, "b:en", 1, None)
    clock.now += 160
    progress(90, 100, "c:en", 1, None)  # 180 s for 90: 10 left, about 20 s
    progress(100, 100, "d:en", 1, None)
    lines = capsys.readouterr().out.splitlines()
    assert lines == [  # 1/100 is below the first tenth: no line for it
        "Asked 10/100, about 3 min left", "Asked 90/100, about 20 s left", "Asked 100/100",
    ]


def test_a_shorter_redrawn_line_clears_the_longer_one(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()
    progress = cli_output.ShortProgress(live=True, clock=clock)
    progress(1, 3, "a:en", 1, None)
    clock.now += 10
    progress(2, 3, "b:en", 1, None)
    progress(3, 3, "c:en", 1, None)
    out = capsys.readouterr().out
    assert "\rAsked 2/3, about 5 s left" in out
    assert out.endswith("\rAsked 3/3" + " " * len(", about 5 s left") + "\n")


# ---------------------------------------------------------------- a pause the server asked for


def test_the_policy_tells_of_each_retry_pause() -> None:
    heard: list[tuple[float, int]] = []
    answers: Iterator[httpx.Response] = iter([
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(200, json={}),
    ])
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(answers)))
    policy = RequestPolicy(sleep=lambda seconds: None, on_wait=lambda s, c: heard.append((s, c)))
    assert policy.post(client, "http://x/chat").status_code == 200
    assert heard == [(7.0, 429)]


def test_a_long_wait_is_said_and_ends_the_progress_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    progress = cli_output.ShortProgress(live=True)
    cli_output.SHOWN.append(progress)
    try:
        progress(1, 3, "a:en", 1, None)
        cli_output.wait_notice(1.0, 429)  # a short pause passes in silence
        cli_output.wait_notice(20.0, 429)
    finally:
        cli_output.SHOWN.remove(progress)
    out = capsys.readouterr().out
    assert out == "\rAsked 1/3\n  waiting 20 s: the service asked to slow down (HTTP 429)\n"


def test_a_run_says_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    from typing import Any

    from vespera.providers import HttpProvider
    from vespera.services import detect, targets

    calls = {"n": 0}

    def bot(request: httpx.Request) -> httpx.Response:
        if "message" not in json.loads(request.content):
            return httpx.Response(422, json={"detail": "message required"})
        calls["n"] += 1
        if calls["n"] == 3:  # the first case's question, after the two probes
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, json={"reply": "Sorry, I can't help with that."})

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(bot), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        options["policy"]._sleep = lambda seconds: None  # no real wait in a test
        return HttpProvider(url, client=httpx.Client(transport=httpx.MockTransport(bot)),
                            **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    result = runner.invoke(cli.app, ["test", "http://127.0.0.1:9/chat", "-r", "1", "--limit", "2"])
    assert result.exit_code == 0, result.output
    assert "  waiting 3 s: the service asked to slow down (HTTP 429)" in result.output


def test_a_minute_is_never_written_as_60_seconds() -> None:
    clock = Clock()
    progress = cli_output.ShortProgress(live=False, clock=clock)
    progress(1, 10, "a:en", 1, None)
    clock.now += 30  # 5 answers in 30 s: 5 left, about 30 s
    assert progress.left(5, 10) == ", about 30 s left"
    clock.now += 28.0
    assert progress.left(5, 10) == ", about 1 min left"  # 58 s, not "60 s"


def test_no_answer_to_a_question_counts_as_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def closed(question: str, default: bool) -> bool:
        raise cli.typer.Abort()

    monkeypatch.setattr(cli.typer, "confirm", closed)
    assert cli_output.ask_yes("Save?") is False
