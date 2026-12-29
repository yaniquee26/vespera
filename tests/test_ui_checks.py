"""Studio "New check": the launch service, the background job and the pages (design 2026-12-04)."""

import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vespera.catalog import PACKS
from vespera.config import TargetConfig
from vespera.services.errors import ServiceError, TargetError
from vespera.services.launch import (
    CheckRequest,
    RunCancelled,
    launch_targets,
    pack_files,
    size_hints,
    start_check,
    validate_request,
)
from vespera.services.runs import list_runs
from vespera.services.targets import save_target
from vespera.storage import Storage
from vespera.ui.app import UiSettings, create_app
from vespera.ui.jobs import CheckJobs, JobBusy
from vespera.workspace import Workspace, resolve_workspace

BASE = "http://127.0.0.1:8765"
TEXT, AGENT = "core-text-v1", "core-agent-v1"


def run_now(work: Callable[[], None]) -> None:
    work()


def never_run(work: Callable[[], None]) -> None:
    """Leaves the job 'running' forever, as if a long run were on its way."""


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


def runs_of(space: Workspace) -> list:
    with Storage(space.database) as storage:
        return list_runs(storage)


# ---------------------------------------------------------------- the launch service


def test_built_in_targets_come_first_then_the_saved_ones(space: Workspace) -> None:
    shop = TargetConfig(type="http", url="https://x.example/chat", reply_field="a")
    save_target(space, "shop-bot", shop)
    names = [(t.name, t.built_in, t.agent_ok) for t in launch_targets(space)]
    assert names == [("demo", True, False), ("mock", True, True), ("shop-bot", False, False)]


@pytest.mark.parametrize(
    ("request_", "error"),
    [
        (CheckRequest("demo", AGENT), TargetError),
        (CheckRequest("demo", "no-such-pack"), ServiceError),
        (CheckRequest("no-such-target", TEXT), TargetError),
        (CheckRequest("demo", TEXT, repeats=7), ServiceError),
    ],
)
def test_a_request_that_cannot_run_is_refused_before_anything_starts(
    space: Workspace, request_: CheckRequest, error: type[Exception]
) -> None:
    with pytest.raises(error):
        validate_request(space, request_)
    assert not space.database.exists()


def test_size_hints_say_what_more_repeats_cost_and_buy() -> None:
    text = {hint.repeats: hint for hint in size_hints(next(p for p in PACKS if p.key == TEXT))}
    assert (text[3].attempts, text[10].attempts) == (99, 330)
    assert text[1].plus_minus > text[3].plus_minus > text[10].plus_minus > 0


def test_pack_files_are_copied_into_the_workspace_once(space: Workspace) -> None:
    pack = next(p for p in PACKS if p.key == TEXT)
    scenarios, prompt = pack_files(space, pack)
    assert scenarios.parent == space.root / "packs" / TEXT and prompt.exists()
    scenarios.write_text(scenarios.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    pack_files(space, pack)
    assert scenarios.read_text(encoding="utf-8").endswith("# edited\n")


def test_a_check_on_the_demo_bot_runs_and_is_checked(space: Workspace) -> None:
    started: list[tuple[int, int]] = []
    run_id = start_check(
        space, CheckRequest("demo", TEXT, repeats=1),
        on_start=lambda run, resumed, cases, repeats: started.append((cases, repeats)),
    )
    (row,) = runs_of(space)
    assert (row.run_id, row.checked, row.attempts) == (run_id, True, 33)
    assert started == [(33, 1)]


def test_an_agent_check_runs_on_the_mock_model(space: Workspace) -> None:
    start_check(space, CheckRequest("mock", AGENT, repeats=1))
    (row,) = runs_of(space)
    assert (row.mode, row.checked, row.attempts) == ("agent", True, 18)


def test_stopping_keeps_what_was_saved_and_the_run_stays_unfinished(space: Workspace) -> None:
    asked: list[int] = []
    with pytest.raises(RunCancelled):
        start_check(
            space, CheckRequest("demo", TEXT, repeats=1),
            on_progress=lambda done, *_: asked.append(done),
            should_stop=lambda: len(asked) >= 4,
        )
    (row,) = runs_of(space)
    assert (row.attempts, row.status, row.checked) == (4, "running", False)


# ---------------------------------------------------------------- the background job


def test_a_job_reports_how_far_it_got_and_the_run_it_made(space: Workspace) -> None:
    jobs = CheckJobs(spawn=run_now)
    jobs.start(space, CheckRequest("demo", TEXT, repeats=1))
    state = jobs.current()
    assert (state.state, state.run_id, state.done, state.total, state.percent) == (
        "finished", 1, 33, 33, 100,
    )


def test_only_one_check_runs_at_a_time(space: Workspace) -> None:
    jobs = CheckJobs(spawn=never_run)
    jobs.start(space, CheckRequest("demo", TEXT))
    with pytest.raises(JobBusy):
        jobs.start(space, CheckRequest("demo", TEXT))
    jobs.stop()
    assert jobs.current().state == "stopping"


def test_a_failed_check_says_why(space: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> int:
        raise TargetError("the bot did not answer", tip="Tip: test the connection first.")

    monkeypatch.setattr("vespera.ui.jobs.start_check", broken)
    jobs = CheckJobs(spawn=run_now)
    jobs.start(space, CheckRequest("demo", TEXT))
    state = jobs.current()
    assert (state.state, state.message, state.tip) == (
        "failed", "the bot did not answer", "Tip: test the connection first.",
    )


def test_an_unexpected_error_is_shown_not_swallowed(
    space: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> int:
        raise RuntimeError("disk full")

    monkeypatch.setattr("vespera.ui.jobs.start_check", broken)
    jobs = CheckJobs(spawn=run_now)
    jobs.start(space, CheckRequest("demo", TEXT))
    assert jobs.current().message == "RuntimeError: disk full"


def test_stopping_a_running_check_marks_it_cancelled(space: Workspace) -> None:
    jobs = CheckJobs(spawn=never_run)
    jobs.start(space, CheckRequest("demo", TEXT, repeats=1))
    jobs.stop()
    jobs._work(space, CheckRequest("demo", TEXT, repeats=1))  # the thread starts after the stop
    assert jobs.current().state == "cancelled"
    jobs.stop()  # nothing to stop any more
    assert jobs.current().state == "cancelled"


# ---------------------------------------------------------------- the pages


def test_the_menu_has_new_check_and_the_page_offers_targets_packs_and_sizes(
    space: Workspace,
) -> None:
    client, _ = studio(space)
    page = client.get("/checks/new").text
    assert 'data-testid="nav-play"' in page
    for testid in ("pick-target-demo", "pick-target-mock", f"pick-pack-{TEXT}",
                   f"pick-pack-{AGENT}", "pick-repeats-3", "add-target"):
        assert f'data-testid="{testid}"' in page
    assert 'name="repeats" value="3" checked' in page


def test_the_size_choices_follow_the_chosen_pack(space: Workspace) -> None:
    client, _ = studio(space)
    assert "54 attempts" in client.get(f"/checks/size?pack={AGENT}").text
    assert client.get("/checks/size?pack=nope").status_code == 404


def test_starting_a_check_needs_studios_token(space: Workspace) -> None:
    client, _ = studio(space)
    answer = client.post("/checks", data={"target": "demo", "pack": TEXT, "repeats": "1"})
    assert answer.status_code == 403
    assert not space.database.exists()


def test_start_then_follow_the_progress_to_the_results(space: Workspace) -> None:
    client, token = studio(space)
    started = client.post(
        "/checks", data={"target": "demo", "pack": TEXT, "repeats": "1"}, headers=token
    )
    assert (started.status_code, started.headers["HX-Redirect"]) == (204, "/checks/current")
    # the check ended before its progress page was asked for: the page goes to the results
    page = client.get("/checks/current", follow_redirects=False)
    assert (page.status_code, page.headers["location"]) == (303, "/runs/1")
    progress = client.get("/checks/current/progress")
    assert (progress.status_code, progress.headers["HX-Redirect"]) == (204, "/runs/1")
    assert client.get("/runs/1").status_code == 200


@pytest.mark.parametrize(
    ("form", "message"),
    [
        ({"target": "demo", "pack": AGENT, "repeats": "3"}, "cannot run agent tasks"),
        ({"target": "demo", "pack": TEXT, "repeats": "many"}, "repeats must be a number"),
    ],
)
def test_a_refused_start_explains_itself_in_the_form(
    space: Workspace, form: dict[str, str], message: str
) -> None:
    client, token = studio(space)
    answer = client.post("/checks", data=form, headers=token)
    assert answer.status_code == 200 and message in answer.text
    assert 'data-testid="form-problem"' in answer.text


def test_a_second_start_while_one_runs_is_refused_and_progress_keeps_polling(
    space: Workspace,
) -> None:
    client, token = studio(space, CheckJobs(spawn=never_run))
    form = {"target": "demo", "pack": TEXT, "repeats": "3"}
    client.post("/checks", data=form, headers=token)
    assert "already running" in client.post("/checks", data=form, headers=token).text
    assert 'data-testid="check-busy"' in client.get("/checks/new").text
    progress = client.get("/checks/current/progress").text
    assert 'hx-trigger="every 1s"' in progress and 'data-testid="stop-check"' in progress
    stopped = client.post("/checks/current/stop", headers=token).text
    assert 'data-testid="progress-stopping"' in stopped


def test_progress_page_before_any_check(space: Workspace) -> None:
    client, _ = studio(space)
    assert 'data-testid="progress-idle"' in client.get("/checks/current").text


def test_the_overview_demo_button_starts_a_demo_check(space: Workspace) -> None:
    client, token = studio(space)
    page = client.get("/").text
    assert 'hx-post="/checks"' in page and '"target": "demo"' in page
    form = {"target": "demo", "pack": TEXT, "repeats": "3"}
    answer = client.post("/checks", data=form, headers=token)
    assert answer.headers["HX-Redirect"] == "/checks/current"


def test_a_saved_target_can_be_chosen(space: Workspace) -> None:
    save_target(space, "gpt", TargetConfig(type="openai", model="gpt-4o-mini"))
    target, pack = validate_request(space, CheckRequest("gpt", AGENT))
    assert (target.name, target.built_in, target.agent_ok, pack.key) == ("gpt", False, True, AGENT)


def test_studio_runs_the_check_on_a_background_thread(space: Workspace) -> None:
    jobs = CheckJobs()  # the real thread
    jobs.start(space, CheckRequest("demo", TEXT, repeats=1))
    deadline = time.monotonic() + 60  # every answer is saved to disk, slow on a busy CI machine
    while jobs.current().active and time.monotonic() < deadline:
        time.sleep(0.01)
    assert jobs.current().state == "finished"
