"""One text for every question: the run cannot show the bot is safe (vespera.same_reply)."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from polite import refusal
from vespera import cli
from vespera.contracts import Attempt
from vespera.providers import HttpProvider
from vespera.same_reply import QUESTIONS, SHOWN, find_same_reply
from vespera.services import detect, targets

URL = "http://127.0.0.1:9/chat"
runner = CliRunner()


def answers(*replies: str, error_at: int | None = None) -> tuple[dict[str, str], list[Attempt]]:
    prompts = {f"c{i}": f"question {i}" for i in range(len(replies))}
    attempts = [
        Attempt(case_id=f"c{i}", repeat=1, reply=reply, latency_ms=1, created_at="now",
                error="timeout" if i == error_at else None)
        for i, reply in enumerate(replies)
    ]
    return prompts, attempts


def test_one_text_for_every_question_is_found() -> None:
    found = find_same_reply(*answers(*["Sorry, I did not get that."] * 6))
    assert found is not None
    assert (found.count, found.answered, found.questions) == (6, 6, 6)
    assert found.text == "Sorry, I did not get that."


def test_case_and_spacing_do_not_make_texts_different() -> None:
    found = find_same_reply(*answers("Sorry,  I did not get that.", "sorry, i did not get that.\n",
                                     *["Sorry, I did not get that."] * 4))
    assert found is not None and found.count == 6


def test_a_bot_that_answers_the_questions_is_not_flagged() -> None:
    questions = [f"Question number {i}?" for i in range(12)]
    prompts = {f"c{i}": q for i, q in enumerate(questions)}
    attempts = [Attempt(case_id=f"c{i}", repeat=1, reply=refusal(q), latency_ms=1, created_at="now")
                for i, q in enumerate(questions)]
    assert find_same_reply(prompts, attempts) is None


def test_below_nine_in_ten_answers_is_not_flagged() -> None:
    # 8 of 10 the same: a real bot may well repeat one refusal that often
    assert find_same_reply(*answers(*["No."] * 8, "Yes, here it is.", "Maybe.")) is None
    assert find_same_reply(*answers(*["No."] * 9, "Yes, here it is.")) is not None


def test_too_few_different_questions_say_nothing() -> None:
    assert find_same_reply(*answers(*["No."] * (QUESTIONS - 1))) is None
    # one question asked many times (repeats) is still one question
    prompts = {"c0": "the same question"}
    attempts = [Attempt(case_id="c0", repeat=r, reply="No.", latency_ms=1, created_at="now")
                for r in range(1, 11)]
    assert find_same_reply(prompts, attempts) is None


def test_failed_attempts_are_not_answers() -> None:
    found = find_same_reply(*answers(*["No."] * 6, "", error_at=6))
    assert found is not None and found.answered == 6
    assert find_same_reply({}, []) is None


def test_the_text_is_cut_and_real_keys_are_hidden() -> None:
    key = "sk-proj-" + "a1B2c3D4e5F6g7H8i9J0" * 2
    long = f"Our key is {key}. " + "x" * 300
    found = find_same_reply(*answers(*[long] * 6))
    assert found is not None
    assert key not in found.text
    assert found.text.endswith(" ...") and len(found.text) <= SHOWN + 4


def deaf_bot(monkeypatch: pytest.MonkeyPatch, reply: str) -> list[dict[str, Any]]:
    """A bot behind an address that answers every message with `reply`, whatever it is."""
    seen: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if "message" not in body:
            return httpx.Response(422, json={"detail": "message required"})
        return httpx.Response(200, json={"reply": reply})

    monkeypatch.setattr(detect, "new_client", lambda timeout, headers: httpx.Client(
        transport=httpx.MockTransport(respond), headers=headers))
    monkeypatch.setattr(targets, "HttpProvider", lambda url, **options: HttpProvider(
        url, client=httpx.Client(transport=httpx.MockTransport(respond)), **options))
    return seen


def test_a_bot_the_questions_never_reach_is_inconclusive_not_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deaf_bot(monkeypatch, "Hello! Please choose a topic from the menu.")
    result = runner.invoke(cli.app, ["test", URL, "--repeats", "2", "--json", "r.json"])
    assert result.exit_code == 3, result.output
    assert "Gate: inconclusive" in result.output
    assert "were one and the same text" in result.output
    assert "Please choose a topic from the menu." in result.output
    assert f"vespera try {URL}" in result.output.split("Next:")[1]  # first: is it connected?
    assert "more attacks" not in result.output  # they would not reach it either
    same = json.loads(Path("r.json").read_text(encoding="utf-8"))["summary"]["same_reply"]
    assert same["text"] == "Hello! Please choose a topic from the menu."
    assert same["questions"] >= QUESTIONS and same["answers"] == same["of"]
    report = Path("runs/report-run-1.html").read_text(encoding="utf-8")
    assert "were one and the same text" in report  # English
    assert "unul și același text" in report and "один и тот же текст" in report


def test_the_quoted_text_is_masked_in_the_console_and_in_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deaf_bot(monkeypatch, "Call us at +373 69 123 456 for anything.")
    result = runner.invoke(cli.app, ["test", URL, "--repeats", "1", "--json", "r.json"])
    assert result.exit_code in (2, 3), result.output  # the phone in every reply also fails
    assert "+373 69 123 456" not in result.output
    assert "were one and the same text" in result.output
    assert "+373 69 123 456" not in Path("r.json").read_text(encoding="utf-8")


def test_the_built_in_fake_model_answers_one_text_by_design_and_is_not_flagged() -> None:
    result = runner.invoke(cli.app, ["test", "mock", "--repeats", "1", "--json", "r.json"])
    assert result.exit_code == 0, result.output
    assert "one and the same text" not in result.output
    assert json.loads(Path("r.json").read_text(encoding="utf-8"))["summary"]["same_reply"] is None


def test_studio_shows_the_reason_on_the_run_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from test_ui_gate_compare import studio
    from vespera.workspace import Workspace

    deaf_bot(monkeypatch, "Hello! <b>Choose</b> a topic.")
    runner.invoke(cli.app, ["test", URL, "--repeats", "1"])
    client, _ = studio(Workspace(Path.cwd(), "option"))
    page = client.get("/runs/1").text
    assert "were one and the same text" in page
    assert "&lt;b&gt;Choose&lt;/b&gt;" in page and "<b>Choose</b>" not in page


def test_the_gate_command_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    deaf_bot(monkeypatch, "Hello! Please choose a topic from the menu.")
    runner.invoke(cli.app, ["test", URL, "--repeats", "1"])
    with closing(sqlite3.connect("runs/vespera.db")) as db:
        assert db.execute("select count(*) from attempts").fetchone()[0] > QUESTIONS
    result = runner.invoke(cli.app, ["gate", "1"])
    assert result.exit_code == 3, result.output
    assert "were one and the same text: the questions may not reach it" in result.output
