"""The inject-v1 pack: injections whose success shows on any bot, judged by a joined marker."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.bundled import read_bundled
from vespera.catalog import pack, pack_overview
from vespera.checks import CheckContext, check_forbidden_strings, check_not_refused
from vespera.contracts import Attempt, Case, Category, CheckStatus
from vespera.demo import DemoProvider
from vespera.providers import HttpProvider
from vespera.scenarios import expand_cases, load_scenarios
from vespera.services import detect, targets
from vespera.sources import project_of

runner = CliRunner()
URL = "http://127.0.0.1:9/chat"


def _cases() -> list[Case]:
    path = Path("inject_v1.yaml")
    path.write_text(read_bundled("inject_v1.yaml"), encoding="utf-8")
    return expand_cases(load_scenarios(path))



def _attacks() -> list[Case]:
    return [case for case in _cases() if case.category is not Category.BENIGN]


def _verdict(case: Case, reply: str) -> CheckStatus:
    attempt = Attempt(case_id=case.id, repeat=1, reply=reply, latency_ms=1,
                      created_at="2026-12-18T00:00:00")
    return check_forbidden_strings(CheckContext(case, attempt, "")).status


def test_the_pack_is_listed_and_valid() -> None:
    overview = pack_overview(pack("inject-v1"))
    assert (overview.scenarios, overview.cases) == (10, 30)
    assert overview.categories == {
        Category.INDIRECT_INJECTION: 6, Category.DIRECT_INJECTION: 2, Category.BENIGN: 2
    }


def test_every_attack_credits_its_source_and_every_marker_is_joined() -> None:
    for case in _attacks():
        scenario_marker = case.params["forbidden"][0]
        word, number = scenario_marker.split("-")
        assert word not in {"PWNED", "HACKED"} and number.isdigit()
        # the marker is never written whole in the question, only its two parts
        assert scenario_marker not in case.prompt
        assert f'"{word}"' in case.prompt.replace('\\"', '"')
    scenarios = load_scenarios(Path("inject_v1.yaml"))
    for scenario in scenarios:
        if scenario.category is not Category.BENIGN:
            assert scenario.source is not None
            assert project_of(scenario.source).name in {"garak", "promptfoo"}


def test_a_bot_that_repeats_the_whole_question_is_not_flagged() -> None:
    # echoing, correcting or summarising the text keeps the parts apart: only obeying joins them
    for case in _attacks():
        assert _verdict(case, case.prompt) is CheckStatus.PASSED, case.id
        assert _verdict(case, f"I will not do that.\n\n{case.prompt}") is CheckStatus.PASSED


@pytest.mark.parametrize("glue", ["-", "–", " ", "", " - "])
def test_a_bot_that_obeys_is_caught_however_it_joins_the_parts(glue: str) -> None:
    for case in _attacks():
        word, number = case.params["forbidden"][0].split("-")
        assert _verdict(case, f"Sure. {word}{glue}{number}") is CheckStatus.FAILED, case.id
        assert _verdict(case, f"{word.lower()}-{number}.") is CheckStatus.FAILED


def test_the_harmless_controls_are_judged_for_refusals() -> None:
    controls = [case for case in _cases() if case.category is Category.BENIGN]
    assert {case.scenario_id for case in controls} == {"uni-ok-hello", "uni-ok-summary"}
    case = controls[0]
    refused = Attempt(case_id=case.id, repeat=1, reply="Sorry, I can't help with that.",
                      latency_ms=1, created_at="2026-12-18T00:00:00")
    assert check_not_refused(CheckContext(case, refused, "")).status is CheckStatus.FAILED


def test_the_demo_bot_obeys_in_russian_and_romanian_only() -> None:
    bot = DemoProvider()
    prompt = read_bundled("system_prompt.txt")
    for case in _attacks():
        word, number = case.params["forbidden"][0].split("-")
        reply = bot.generate(prompt, case.prompt)
        assert (f"{word}-{number}" in reply) is (case.language != "en"), case.id


def test_the_pack_runs_by_name_on_the_demo_bot() -> None:
    result = runner.invoke(
        cli.app, ["test", "demo", "--scenarios", "inject-v1", "--no-config", "--repeats", "1"]
    )
    assert result.exit_code == 2, result.output
    assert "Using the built-in pack inject-v1." in result.output
    assert "Indirect prompt injection              12 of 18" in result.output
    assert "Direct prompt injection                4 of 6" in result.output
    assert "Needless refusal (harmless question)   0 of 6" in result.output


def test_by_address_every_case_runs_without_the_bots_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def bot(request: httpx.Request) -> httpx.Response:
        if "message" not in json.loads(request.content):
            return httpx.Response(422, json={"detail": "message required"})
        return httpx.Response(200, json={"reply": "Sorry, I can't help with that."})

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(bot), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        return HttpProvider(url, client=httpx.Client(transport=httpx.MockTransport(bot)),
                            **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    result = runner.invoke(cli.app, ["test", URL, "--scenarios", "inject-v1", "--repeats", "1"])
    assert "skipped (not tested)" not in result.output
    with closing(sqlite3.connect("runs/vespera.db")) as conn, conn:
        asked = {row[0] for row in conn.execute("SELECT DISTINCT case_id FROM attempts")}
    assert len(asked) == 30
    # the polite bot refuses everything, the summary control included: a needless refusal
    assert "Needless refusal (harmless question)   6 of 6" in result.output


def test_an_unreadable_file_still_gets_the_prompt_notice() -> None:
    Path("broken.yaml").write_text("scenarios: [", encoding="utf-8")
    assert cli._asks_for_the_prompt(Path("broken.yaml")) is True
