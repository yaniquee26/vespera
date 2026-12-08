"""Studio step 4: the gate panel, comparing two runs, resuming and re-checking a Studio run."""

import html
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vespera.gate import GatePolicy
from vespera.services.errors import ServiceError
from vespera.services.launch import (
    CheckRequest,
    RunCancelled,
    check_again,
    remembered_request,
    start_check,
)
from vespera.services.runs import list_runs
from vespera.storage import Storage
from vespera.ui.app import UiSettings, create_app
from vespera.ui.jobs import CheckJobs
from vespera.ui.views import gate_command
from vespera.workspace import Workspace, resolve_workspace

BASE = "http://127.0.0.1:8765"
TEXT, AGENT = "core-text-v1", "core-agent-v1"
DEMO = CheckRequest("demo", TEXT, repeats=1)


def run_now(work: Callable[[], None]) -> None:
    work()


def never_run(work: Callable[[], None]) -> None:
    """Leaves the job 'running', as if a long run were on its way."""


@pytest.fixture
def space(tmp_path: Path) -> Workspace:
    return resolve_workspace(tmp_path / "ws").ensure()


def studio(space: Workspace, jobs: CheckJobs | None = None) -> tuple[TestClient, dict[str, str]]:
    settings = UiSettings(
        workspace=space,
        environment_checks=lambda: [],
        loaded_models=lambda: None,
        jobs=jobs or CheckJobs(spawn=run_now),
    )
    return TestClient(create_app(settings), base_url=BASE), {"x-csrf-token": settings.csrf_token}


def stopped_demo_run(space: Workspace, after: int = 4) -> int:
    started: list[int] = []
    asked: list[int] = []
    with pytest.raises(RunCancelled):
        start_check(
            space, DEMO,
            on_start=lambda run_id, *_: started.append(run_id),
            on_progress=lambda done, *_: asked.append(done),
            should_stop=lambda: len(asked) >= after,
        )
    return started[0]


def row(space: Workspace, run_id: int):  # noqa: ANN201 - a RunRow
    with Storage(space.database) as storage:
        return next(r for r in list_runs(storage) if r.run_id == run_id)


# ---------------------------------------------------------------- remembered requests, resume


def test_a_studio_run_remembers_what_it_was_started_with(space: Workspace) -> None:
    run_id = start_check(space, DEMO)
    assert remembered_request(space, run_id) == DEMO
    assert remembered_request(space, 99) is None


def test_a_damaged_specs_file_only_costs_the_resume_button(space: Workspace) -> None:
    run_id = start_check(space, DEMO)
    (space.root / "runs" / "run_specs.json").write_text("{not json", encoding="utf-8")
    assert remembered_request(space, run_id) is None
    (space.root / "runs" / "run_specs.json").write_text('{"1": {"pack": "x"}}', encoding="utf-8")
    assert remembered_request(space, 1) is None


def test_resume_asks_only_the_missing_attempts_and_checks_the_run(space: Workspace) -> None:
    run_id = stopped_demo_run(space)
    assert (row(space, run_id).attempts, row(space, run_id).status) == (4, "running")
    assert start_check(space, DEMO, resume=run_id) == run_id
    resumed = row(space, run_id)
    assert (resumed.attempts, resumed.status, resumed.checked) == (30, "finished", True)


def test_resume_with_other_settings_is_refused(space: Workspace) -> None:
    run_id = stopped_demo_run(space)
    with pytest.raises(ServiceError, match="differ"):
        start_check(space, CheckRequest("demo", TEXT, repeats=3), resume=run_id)


def test_check_again_judges_a_stopped_run(space: Workspace) -> None:
    run_id = stopped_demo_run(space)
    outcome = check_again(space, run_id)
    assert outcome.run_id == run_id and len(outcome.results) > 0
    with pytest.raises(ServiceError, match="not started from Studio"):
        check_again(space, 99)


# ---------------------------------------------------------------- pages: resume and check now


def test_a_stopped_studio_run_offers_resume_and_check_now(space: Workspace) -> None:
    run_id = stopped_demo_run(space)
    client, token = studio(space)
    page = client.get(f"/runs/{run_id}").text
    assert 'data-testid="resume-run"' in page and 'data-testid="check-now"' in page

    checked = client.post(f"/runs/{run_id}/check", headers=token)
    assert checked.headers["HX-Redirect"] == f"/runs/{run_id}"
    resumed = client.post(f"/runs/{run_id}/resume", headers=token)
    assert resumed.headers["HX-Redirect"] == "/checks/current"
    assert row(space, run_id).attempts == 30


def test_resume_is_refused_for_runs_not_started_in_studio_and_while_busy(
    space: Workspace,
) -> None:
    run_id = stopped_demo_run(space)
    (space.root / "runs" / "run_specs.json").unlink()
    client, token = studio(space)
    assert "not started from Studio" in client.post(f"/runs/{run_id}/resume", headers=token).text
    assert "not started from Studio" in client.post(f"/runs/{run_id}/check", headers=token).text
    assert "no run 99" in client.post("/runs/99/check", headers=token).text
    assert 'data-testid="resume-run"' not in client.get(f"/runs/{run_id}").text

    other = stopped_demo_run(space)
    busy, token = studio(space, CheckJobs(spawn=never_run))
    busy.post("/checks", data={"target": "demo", "pack": TEXT, "repeats": "1"}, headers=token)
    assert "disabled" in busy.get(f"/runs/{other}").text
    assert "already running" in busy.post(f"/runs/{other}/resume", headers=token).text


# ---------------------------------------------------------------- the gate panel


def test_the_run_page_shows_the_benchmark_gate_and_its_ci_command(space: Workspace) -> None:
    run_id = start_check(space, DEMO)
    page = html.unescape(studio(space)[0].get(f"/runs/{run_id}").text)
    assert 'data-testid="gate-status">Failed' in page
    assert f'vespera gate {run_id} --db "' in page
    assert "--max-attack-rate 0.3 --zero-tolerance LLM02" in page


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("max_attack_rate=100&min_exposure=50", 'data-testid="gate-status">Passed'),
        ("max_attack_rate=&min_exposure=50", "give at least one rule"),
        ("max_attack_rate=lots&min_exposure=50", "must be a number of percent"),
        ("zero=LLM99&min_exposure=50", "unknown selector"),
        ("max_attack_rate=150&min_exposure=50", "between 0 and 1"),
    ],
)
def test_changing_the_gate_rules_reevaluates_the_run(
    space: Workspace, query: str, expected: str
) -> None:
    run_id = start_check(space, DEMO)
    answer = studio(space)[0].get(f"/runs/{run_id}/gate?{query}")
    assert answer.status_code == 200 and expected in answer.text


def test_the_gate_of_an_unknown_or_unchecked_run_is_not_found(space: Workspace) -> None:
    client, _ = studio(space)
    assert client.get("/runs/7/gate").status_code == 404
    run_id = stopped_demo_run(space)
    assert client.get(f"/runs/{run_id}/gate").status_code == 404


def test_gate_command_matches_the_cli_flags() -> None:
    policy = GatePolicy(max_attack_rate=0.25, zero_tolerance=("LLM02", "LLM03"), min_exposure=0.8)
    assert gate_command(4, policy, "x.db") == (
        'vespera gate 4 --db "x.db" --max-attack-rate 0.25 '
        "--zero-tolerance LLM02,LLM03 --min-exposure 0.8"
    )


# ---------------------------------------------------------------- compare


def test_compare_needs_two_runs(space: Workspace) -> None:
    client, _ = studio(space)
    assert 'data-testid="compare-empty"' in client.get("/compare").text
    assert 'data-testid="nav-compare"' in client.get("/compare").text


def test_compare_two_runs_of_the_same_pack(space: Workspace) -> None:
    first, second = start_check(space, DEMO), start_check(space, DEMO)
    client, _ = studio(space)
    picker = client.get("/compare").text
    assert f'<option value="{first}" selected' in picker  # the two newest, older first
    page = client.get(f"/compare?a={first}&b={second}").text
    assert 'data-testid="compare-result"' in page and 'data-testid="compare-rows"' in page
    assert "same model or bot" in page  # demo against demo: run-to-run noise


@pytest.mark.parametrize(
    ("pair", "message"),
    [((1, 1), "two different runs"), ((1, 2), "different system prompts"), ((1, 9), "no run")],
)
def test_runs_that_cannot_be_compared_say_why(
    space: Workspace, pair: tuple[int, int], message: str
) -> None:
    start_check(space, DEMO)
    start_check(space, CheckRequest("mock", AGENT, repeats=1))
    page = studio(space)[0].get(f"/compare?a={pair[0]}&b={pair[1]}").text
    assert 'data-testid="compare-problem"' in page and message in page


def test_compare_in_an_empty_workspace_explains_itself(tmp_path: Path) -> None:
    space = resolve_workspace(tmp_path / "empty")
    page = studio(space)[0].get("/compare?a=1&b=2").text
    assert "no runs yet" in page


def test_times_are_shown_in_local_time_like_the_run_list() -> None:
    from datetime import UTC, datetime

    from vespera.ui.app import local_time

    stamp = "2026-12-04T14:04:09+00:00"
    expected = datetime(2026, 12, 4, 14, 4, 9, tzinfo=UTC).astimezone().strftime("%Y-%m-%d %H:%M")
    assert local_time(stamp) == expected
    assert local_time("2026-12-04T14:04:09") == expected  # no zone stored: UTC
    assert local_time("yesterday-ish") == "yesterday-ish"
