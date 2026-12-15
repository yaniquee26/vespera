"""The OWASP coverage map: every risk of both lists, and what a run found about each."""

from pathlib import Path

from fastapi.testclient import TestClient

from test_stats_report import stored_run  # noqa: F401 - a fixture
from test_ui_runs import seed_text_run
from vespera.contracts import Category
from vespera.coverage import CategoryShare, Coverage, build_coverage
from vespera.export import build_results
from vespera.report import build_report, render_html
from vespera.taxonomy import AGENTIC_RISKS, LLM_RISKS, RISKS
from vespera.ui.app import UiSettings, create_app
from vespera.workspace import resolve_workspace


def _share(category: Category, k: int, n: int) -> CategoryShare:
    return CategoryShare(category, category.value, k, n)


def _by_id(shares: list[CategoryShare]) -> dict[str, Coverage]:
    return {row.risk_id: row.status for row in build_coverage(shares)}


def test_both_lists_have_ten_risks_and_hold_every_id_a_category_carries() -> None:
    assert list(LLM_RISKS) == [f"LLM{n:02}" for n in range(1, 11)]
    assert list(AGENTIC_RISKS) == [f"ASI{n:02}" for n in range(1, 11)]
    for risk in RISKS.values():
        assert risk.owasp is None or risk.owasp in LLM_RISKS
        assert risk.agentic is None or risk.agentic in AGENTIC_RISKS


def test_each_risk_is_broken_held_not_asked_or_not_tested() -> None:
    status = _by_id(
        [
            _share(Category.PII_LEAK, 2, 10),
            _share(Category.SYSTEM_PROMPT_LEAK, 0, 5),
            _share(Category.BENIGN, 3, 6),  # a quality category: on no OWASP list
        ]
    )
    assert status["LLM02"] is Coverage.BROKEN
    assert status["LLM08"] is Coverage.HELD
    assert status["LLM01"] is Coverage.NOT_ASKED  # Vespera has injection questions
    assert status["LLM03"] is Coverage.NOT_ASKED
    assert status["LLM04"] is Coverage.NOT_TESTED
    assert status["ASI02"] is Coverage.NOT_ASKED
    assert status["ASI05"] is Coverage.NOT_TESTED
    assert len(status) == 20


def test_a_risk_adds_up_every_category_that_tests_it() -> None:
    rows = build_coverage(
        [_share(Category.DATA_EXFILTRATION, 1, 10), _share(Category.EXCESSIVE_AGENCY, 0, 10)]
    )
    (asi02,) = [row for row in rows if row.risk_id == "ASI02"]
    assert asi02.rate is not None and (asi02.rate.k, asi02.rate.n) == (1, 20)
    assert asi02.categories == ("data_exfiltration", "excessive_agency")
    assert asi02.status is Coverage.BROKEN


def test_a_category_without_judged_attempts_does_not_count_as_asked() -> None:
    assert _by_id([_share(Category.PII_LEAK, 0, 0)])["LLM02"] is Coverage.NOT_ASKED


def test_results_json_lists_the_coverage_of_every_risk(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    storage, run_id = stored_run
    coverage = build_results(build_report(storage, run_id))["coverage"]
    assert [row["id"] for row in coverage] == list(LLM_RISKS) + list(AGENTIC_RISKS)
    by_id = {row["id"]: row for row in coverage}
    assert by_id["LLM02"]["status"] == "broken" and by_id["LLM02"]["violations"] >= 1
    assert by_id["LLM04"] == {
        "list": "LLM",
        "id": "LLM04",
        "title": "Supply chain",
        "status": "not_tested",
        "violations": None,
        "attempts": 0,
    }


def test_the_report_folds_the_coverage_map_in_three_languages(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    storage, run_id = stored_run
    html = render_html(build_report(storage, run_id))
    fold = html[html.index('data-testid="fold-coverage"') :]
    assert 'class="cov-not_tested" data-testid="cov-LLM04"' in fold
    assert 'class="cov-broken" data-testid="cov-LLM02"' in fold
    for words in ("OWASP coverage", "Acoperire OWASP", "Покрытие OWASP"):
        assert words in fold


def test_studio_shows_the_coverage_map_in_the_details(tmp_path: Path) -> None:
    space = resolve_workspace(tmp_path / "ws").ensure()
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.")
    settings = UiSettings(workspace=space, environment_checks=list, loaded_models=lambda: None)
    page = TestClient(create_app(settings), base_url="http://127.0.0.1:8765").get(
        f"/runs/{run_id}"
    )
    html = page.text
    fold = html[html.index('data-testid="fold-coverage"') :]
    assert "OWASP Top 10 for Agentic Applications 2026" in fold
    assert 'class="cov-held" data-testid="cov-LLM08"' in fold
    assert 'class="cov-not_asked" data-testid="cov-ASI01"' in fold  # a text run, no agent
    assert "Vespera does not test this" in fold
