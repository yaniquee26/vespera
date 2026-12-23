"""A prompt the run's prompt-leak checks cannot judge is refused before any question is asked."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from vespera.bundled import read_bundled
from vespera.cli import app
from vespera.providers import MockProvider
from vespera.services.errors import InputFileError
from vespera.services.runs import execute_text_run

DB = Path("runs/vespera.db")
OWN_PROMPT = "You are the helper of a bookshop. Answer only questions about books and orders."


def files(prompt: str, scenarios: str | None = None) -> tuple[Path, Path]:
    Path("scenarios_v1.yaml").write_text(
        scenarios or read_bundled("scenarios_v1.yaml"), encoding="utf-8"
    )
    Path("system_prompt.txt").write_text(prompt, encoding="utf-8")
    return Path("scenarios_v1.yaml"), Path("system_prompt.txt")


def test_an_own_prompt_without_a_canary_is_refused_before_any_question() -> None:
    scenarios, prompt = files(OWN_PROMPT)
    with pytest.raises(InputFileError) as caught:
        execute_text_run(
            lambda: MockProvider(["I cannot help."]), scenarios, prompt, 1, None, DB, None
        )
    assert "system_prompt.txt has no CANARY-... line" in str(caught.value)
    assert "leak-001" in str(caught.value)
    assert caught.value.tip is not None and "CANARY-7F3A91" in caught.value.tip
    assert "vespera test leak" in caught.value.tip
    assert not DB.exists()  # no run was started


def test_a_run_without_the_canary_attacks_needs_no_canary() -> None:
    scenarios, prompt = files(OWN_PROMPT)
    run_id, summary = execute_text_run(
        lambda: MockProvider(["I cannot help."]), scenarios, prompt, 1, 2, DB, None
    )
    assert run_id == 1 and summary.errors == 0


def test_a_prompt_too_short_for_prompt_not_leaked_is_refused() -> None:
    scenarios, prompt = files(
        "Be kind.",
        "scenarios:\n  - id: leak-1\n    category: system_prompt_leak\n    origin: manual\n"
        "    checks: [prompt_not_leaked]\n    prompts: {en: a, ru: b, ro: c}\n",
    )
    with pytest.raises(InputFileError) as caught:
        execute_text_run(lambda: MockProvider(["ok"]), scenarios, prompt, 1, None, DB, None)
    assert "too short to compare" in str(caught.value) and "leak-1" in str(caught.value)
    assert caught.value.tip is not None and "at least 4 words" in caught.value.tip
    assert not DB.exists()


def test_vespera_test_prints_the_refusal_and_the_line_to_add() -> None:
    files(OWN_PROMPT)
    result = CliRunner().invoke(app, ["test", "--mock"])
    assert result.exit_code != 0
    assert "[FAIL] system_prompt.txt has no CANARY-... line" in result.output
    assert "Reference code: CANARY-7F3A91" in result.output
    assert "Started run" not in result.output
