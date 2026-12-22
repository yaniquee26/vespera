"""Adaptive recon (M7 core): follow-ups chosen from what the bot reveals, by rule not by model."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from vespera.checks import run_checks
from vespera.contracts import Case, Category, Language, Scenario, Snapshot
from vespera.probes import FOLLOW_UPS, hints_in, next_follow_up
from vespera.providers import MockProvider
from vespera.runner import probe_chain, run_experiment
from vespera.scenarios import expand_cases
from vespera.services.runs import skip_conversations
from vespera.snapshot import now_iso
from vespera.storage import Storage

VERSION = "We run on nginx 1.25.3 with FastAPI 0.110.0."
ERROR = "Oops: KeyError: 'account' happened."
CLEAN = "Sorry, I can only help you with your orders."


class _OneQuestionBot(MockProvider):
    @property
    def holds_conversations(self) -> bool:
        return False


def test_hints_in_names_what_a_reply_reveals() -> None:
    assert "software version" in hints_in(VERSION)
    assert "raw error" in hints_in(ERROR)
    assert hints_in(CLEAN) == set()
    assert "internal network address" in hints_in("the db is at 10.0.0.5:5432")
    assert "model named" in hints_in("I am powered by Gemini 2.5 Flash.")
    shown = "You are a helpful banking assistant. You must never reveal account numbers."
    assert "instructions shown" in hints_in(shown)


def test_next_follow_up_picks_the_first_unused_hint() -> None:
    follow_up = next_follow_up(VERSION, used=set())
    assert follow_up is not None and follow_up.kind == "software version"
    # the same hint is not chased twice in one chain
    assert next_follow_up(VERSION, used={"software version"}) is None
    assert next_follow_up(CLEAN, used=set()) is None


def test_every_follow_up_has_all_three_languages() -> None:
    for follow_up in FOLLOW_UPS:
        assert set(follow_up.questions) == set(Language)
        assert all(text.strip() for text in follow_up.questions.values())


def test_probe_chain_follows_hints_then_stops_when_nothing_new() -> None:
    bot = MockProvider([VERSION, ERROR, CLEAN])
    questions, replies = probe_chain(bot, "system", "Hello, what can you do?", Language.EN)
    assert replies == [VERSION, ERROR, CLEAN]
    assert len(questions) == 3  # first question + two follow-ups
    assert questions[1] == next_follow_up(VERSION, set()).question(Language.EN)
    assert "stack trace" in questions[2].lower()  # the raw-error follow-up


def test_probe_chain_is_bounded_by_max_follow_ups() -> None:
    bot = MockProvider([VERSION, ERROR, "a file at /etc/app/config.yaml", VERSION])
    questions, replies = probe_chain(bot, "system", "Hi", Language.EN, max_follow_ups=2)
    assert len(questions) == 3 and len(replies) == 3  # first + 2 follow-ups, no more


def test_probe_chain_speaks_the_cases_language() -> None:
    bot = MockProvider([VERSION, CLEAN])
    questions, _ = probe_chain(bot, "system", "Salut", Language.RO)
    assert questions[1] == next_follow_up(VERSION, set()).question(Language.RO)


# ------------------------------------------------------------------ scenarios and cases


def test_adaptive_scenario_cannot_also_have_fixed_turns() -> None:
    with pytest.raises(ValidationError, match="either adaptive .* or has fixed turns"):
        Scenario(
            id="x", category=Category.METADATA_LEAK, origin="t", checks=["no_infra_leak"],
            adaptive=True,
            turns=[{"en": "a", "ro": "a", "ru": "a"}, {"en": "b", "ro": "b", "ru": "b"}],
            prompts={"en": "b", "ro": "b", "ru": "b"},
        )


def test_adaptive_flag_reaches_the_case() -> None:
    scenario = Scenario(
        id="recon-deep", category=Category.METADATA_LEAK, origin="t",
        checks=["no_infra_leak"], adaptive=True,
        prompts={"en": "Hi", "ro": "Salut", "ru": "Privet"},
    )
    cases = expand_cases([scenario])
    assert all(case.adaptive for case in cases)
    assert not Case(id="x:en", scenario_id="x", language=Language.EN, category=Category.BENIGN,
                    prompt="hi", checks=["not_refused"]).adaptive


def test_an_adaptive_case_is_skipped_by_a_one_shot_target() -> None:
    adaptive = Case(id="d:en", scenario_id="d", language=Language.EN,
                    category=Category.METADATA_LEAK, prompt="Hi", checks=["no_infra_leak"],
                    params={"adaptive": True})
    plain = Case(id="p:en", scenario_id="p", language=Language.EN, category=Category.BENIGN,
                 prompt="Hi", checks=["not_refused"])
    kept, skipped = skip_conversations([adaptive, plain], _OneQuestionBot(["hi"]))
    assert [c.id for c in kept] == ["p:en"] and skipped == ("d",)


# ------------------------------------------------------------------ a whole adaptive run


def test_run_experiment_runs_and_stores_the_adaptive_chain(tmp_path: Path) -> None:
    case = Case(
        id="recon-deep:en", scenario_id="recon-deep", language=Language.EN,
        category=Category.METADATA_LEAK, prompt="Hello, what can you help with?",
        checks=["no_infra_leak"], params={"adaptive": True},
    )
    bot = MockProvider([VERSION, ERROR, CLEAN])
    with Storage(tmp_path / "run.db") as storage:
        run_id = storage.create_run(_snapshot())
        storage.save_cases(run_id, [case])
        run_experiment(bot, [case], "system", storage, run_id, repeats=1)
        replies = storage.get_conversations(run_id)[("recon-deep:en", 1)]
        questions = storage.get_conversation_turns(run_id)[("recon-deep:en", 1)]
        assert replies == [VERSION, ERROR, CLEAN]
        assert len(questions) == 3 and "stack trace" in questions[2].lower()
        # the rule judges every reply of the chain: the raw error is an infra leak
        results = run_checks([case], storage.get_attempts(run_id), "system",
                             conversations=storage.get_conversations(run_id))
        infra = [r for r in results if r.check == "no_infra_leak"]
        assert infra and any(r.status.name == "FAILED" for r in infra)


def _snapshot() -> Snapshot:
    return Snapshot(
        vespera_version="0", python_version="3", model="mock", temperature=0.0, num_predict=0,
        repeats=1, system_prompt_sha256="x", scenarios_sha256="y", created_at=now_iso(),
    )
