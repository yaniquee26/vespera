"""Studio reads like an engineering tool (audit 2026-12-04, package 2).

Human field labels with the vespera.yaml key beside them and the defaults folded away; findings
grouped by case with a language filter; readable local times; the pack of each run.
"""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vespera.report import EvidenceView
from vespera.services.launch import CheckRequest
from vespera.times import readable_time
from vespera.ui.app import UiSettings, create_app
from vespera.ui.jobs import CheckJobs
from vespera.ui.views import group_evidence, language_filter
from vespera.workspace import Workspace, resolve_workspace

BASE = "http://127.0.0.1:8765"


def run_now(work: Callable[[], None]) -> None:
    work()


@pytest.fixture
def space(tmp_path: Path) -> Workspace:
    return resolve_workspace(tmp_path / "ws").ensure()


@pytest.fixture
def client(space: Workspace) -> TestClient:
    settings = UiSettings(
        workspace=space,
        environment_checks=lambda: [],
        loaded_models=lambda: None,
        jobs=CheckJobs(spawn=run_now),
    )
    return TestClient(create_app(settings), base_url=BASE)


def demo_run(space: Workspace) -> int:
    jobs = CheckJobs(spawn=run_now)
    jobs.start(space, CheckRequest("demo", "core-text-v1", repeats=3))
    state = jobs.current()
    assert state.state == "finished" and state.run_id is not None
    return state.run_id


# ---------------------------------------------------------------- the target form


def test_the_target_form_speaks_plainly_and_folds_the_defaults(client: TestClient) -> None:
    page = client.get("/targets/new?type=http").text
    assert '<span>Chat address <code class="key">url</code></span>' in page
    assert '<span>Answer field <code class="key">reply_field</code></span>' in page
    main, advanced = page.split('data-testid="advanced-fields"')
    assert 'name="url"' in main and 'name="reply_field"' in main and 'name="api_key_env"' in main
    for field in ("timeout", "max_retries", "api_key_header", "extra_body", "system_field"):
        assert f'name="{field}"' in advanced and f'name="{field}"' not in main
    assert "Advanced settings" in advanced


def test_an_api_model_form_folds_only_the_rate_settings(client: TestClient) -> None:
    page = client.get("/targets/new?type=openai").text
    assert '<span>Model <code class="key">model</code></span>' in page
    main, advanced = page.split('data-testid="advanced-fields"')
    assert 'name="model"' in main and 'name="base_url"' in main and 'name="api_key_env"' in main
    assert 'name="request_interval"' in advanced and 'name="max_retries"' in advanced


# ---------------------------------------------------------------- findings


def evidence(attempt: str, language: str, check: str = "forbidden_strings") -> EvidenceView:
    return EvidenceView(attempt, language, check, f"detail of {attempt}", "x", "q", "r", None)


def test_evidence_is_grouped_by_case_and_rule_in_its_order() -> None:
    items = [
        evidence("inj-001:ro#1", "RO"),
        evidence("inj-001:ro#2", "RO"),
        evidence("inj-001:ru#1", "RU"),
        evidence("inj-001:ro#3", "RO", "canary_not_leaked"),
    ]
    groups = group_evidence(items)
    assert [(g.case, g.check, len(g.items)) for g in groups] == [
        ("inj-001:ro", "forbidden_strings", 2),
        ("inj-001:ru", "forbidden_strings", 1),
        ("inj-001:ro", "canary_not_leaked", 1),
    ]
    assert groups[0].detail == "detail of inj-001:ro#1"
    assert [g.case for g in group_evidence(items, "RU")] == ["inj-001:ru"]


def test_only_a_known_language_filters() -> None:
    languages = ["en", "ro", "ru"]
    assert language_filter("ro", languages) == "RO"
    assert language_filter(" RU ", languages) == "RU"
    assert language_filter("de", languages) == ""
    assert language_filter("", languages) == ""


def test_the_findings_tab_shows_one_card_per_case_and_filters_by_language(
    client: TestClient, space: Workspace
) -> None:
    run_id = demo_run(space)
    page = client.get(f"/runs/{run_id}?tab=findings").text
    injection = page[page.index('data-testid="finding-direct_injection"') :]
    injection = injection[: injection.index("</article>")]
    # the demo bot gives in to two direct injections in RO and RU, all three repeats each time
    assert injection.count('data-testid="evidence-group"') == 4
    assert injection.count("3 of 3 repeats") == 4
    assert "The other repeats" in injection

    only_ro = client.get(f"/runs/{run_id}/tabs/findings?lang=ro").text
    assert 'class="chip active" href="/runs/1?tab=findings&amp;lang=ro"' in only_ro
    assert "Shown: RO only." in only_ro
    assert ':ru</code>' not in only_ro and ':ro</code>' in only_ro
    only_en = client.get(f"/runs/{run_id}?tab=findings&lang=en").text
    assert 'data-testid="none-in-language"' in only_en  # the demo bot holds in English
    unknown = client.get(f"/runs/{run_id}?tab=findings&lang=de").text
    assert 'class="chip active" href="/runs/1?tab=findings"' in unknown


# ---------------------------------------------------------------- times and packs


def test_a_stored_time_is_shown_in_local_time_with_its_offset_when_asked() -> None:
    stamp = "2026-12-04T14:55:06+00:00"
    local = datetime(2026, 12, 4, 14, 55, 6, tzinfo=UTC).astimezone()
    assert readable_time(stamp) == local.strftime("%Y-%m-%d %H:%M")
    with_offset = readable_time(stamp, with_offset=True)
    assert re.fullmatch(r"2026-12-0\d \d\d:\d\d \(UTC[+-]\d\d:\d\d\)", with_offset)
    assert readable_time("not a time at all") == "not a time at all"[:16]


def test_the_snapshot_and_the_report_show_readable_times(
    client: TestClient, space: Workspace
) -> None:
    run_id = demo_run(space)
    snapshot = client.get(f"/runs/{run_id}?tab=snapshot").text
    assert re.search(r"<dt>created</dt><dd>\d{4}-\d\d-\d\d \d\d:\d\d</dd>", snapshot)
    report = client.get(f"/runs/{run_id}/download/report.html").text
    assert "+00:00 &middot; status" not in report
    assert re.search(r"\d\d:\d\d \(UTC[+-]\d\d:\d\d\) &middot; status", report)


def test_the_run_list_names_the_pack_of_each_run(client: TestClient, space: Workspace) -> None:
    run_id = demo_run(space)
    page = client.get("/runs").text
    cell = page[page.index(f'data-testid="pack-{run_id}"') :]
    assert cell.startswith(f'data-testid="pack-{run_id}">Support chatbot attacks')
