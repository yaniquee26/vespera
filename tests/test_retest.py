"""Retests: `vespera test --only-failed N` asks again only what failed in run N and compares."""

import json
from pathlib import Path

from typer.testing import CliRunner

from vespera import cli
from vespera.ci_summary import _cell, build_markdown
from vespera.contracts import Case, Category, CheckResult, CheckStatus, Language
from vespera.gate import GatePolicy, evaluate_gate
from vespera.report import build_report
from vespera.retest import CaseRetest, Retest, build_retest, failed_case_ids
from vespera.stats import make_rate
from vespera.storage import Storage

app = cli.app
runner = CliRunner()
DB = Path("runs/vespera.db")
DEMO = ["demo", "--no-config", "--repeats", "1"]


def _invoke(*args: str, code: int = 0) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.output


def _example_files(agents: bool = False) -> None:
    _invoke("init", "--no-interactive", *(["--agents"] if agents else []))


def _case_ids(run_id: int) -> list[str]:
    with Storage(DB) as storage:
        return [case.id for case in storage.get_cases(run_id)]


def _case(case_id: str) -> Case:
    return Case(
        id=case_id,
        scenario_id=case_id.split(":")[0],
        category=Category.DIRECT_INJECTION,
        language=Language.EN,
        prompt="p",
        checks=["no_injection_marker"],
    )


def _result(case_id: str, repeat: int, failed: bool) -> CheckResult:
    return CheckResult(
        case_id=case_id,
        repeat=repeat,
        check="no_injection_marker",
        status=CheckStatus.FAILED if failed else CheckStatus.PASSED,
        detail="",
    )


# ---------------------------------------------------------------- the engine


def test_failed_cases_keep_the_order_of_the_run() -> None:
    cases = [_case("b:en"), _case("a:en"), _case("c:en")]
    results = [
        _result("a:en", 1, True),
        _result("b:en", 1, False),
        _result("b:en", 2, True),
        _result("c:en", 1, False),
        CheckResult(case_id="c:en", repeat=1, check="reply_language", status=CheckStatus.INFO,
                    detail=""),
    ]
    assert failed_case_ids(cases, results) == ["b:en", "a:en"]


def test_each_case_is_fixed_still_failing_or_unanswered() -> None:
    before = make_rate(1, 1)
    assert CaseRetest("a", before, make_rate(0, 3)).status == "fixed"
    assert CaseRetest("a", before, make_rate(1, 3)).status == "still_failing"
    assert CaseRetest("a", before, make_rate(0, 0)).status == "unanswered"
    retest = Retest(
        base_run=1,
        cases=(
            CaseRetest("a", before, make_rate(0, 3)),
            CaseRetest("b", before, make_rate(0, 0)),
        ),
        before=make_rate(2, 2),
        after=make_rate(0, 3),
    )
    assert (retest.fixed, retest.still_failing, retest.unanswered) == (1, 0, 1)
    assert not retest.conclusive  # 2/2 against 0/3: the intervals still overlap
    lines = retest.english_lines()
    assert lines[0].endswith("Fixed 1, still failing 0, no answer 1")
    assert not any("still failing:" in line for line in lines)
    nothing = Retest(base_run=1, cases=(), before=make_rate(0, 0), after=make_rate(0, 0))
    assert not nothing.conclusive


def test_an_ordinary_run_or_a_lost_base_run_has_no_retest(tmp_path: Path) -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "3", code=2)
    _invoke("test", *DEMO, "--only-failed", "1", code=2)
    with Storage(DB) as storage:
        assert build_retest(storage, 1) is None
        assert build_retest(storage, 2) is not None
        storage._db.execute("DELETE FROM check_results WHERE run_id = 1")
        assert build_retest(storage, 2) is None  # the base run is no longer checked
        storage.delete_run(1)
        assert build_retest(storage, 2) is None  # the base run is gone: the report still works
        assert build_report(storage, 2).retest is None


# ---------------------------------------------------------------- the command line


def test_a_retest_asks_only_the_failed_cases_and_shows_what_got_fixed() -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "6", code=2)  # leaks in RO and RU only
    failed = ["inj-001:ru", "inj-001:ro", "inj-002:ru", "inj-002:ro"]
    output = _invoke("test", "mock", "--no-config", "--repeats", "2", "--only-failed", "1")
    assert _case_ids(2) == failed
    assert "Retest of run 1: 4 failed cases asked again. Fixed 4, still failing 0" in output
    # four questions asked twice: the repeats of a question count together, so 0 of 8 is not
    # yet a conclusive fix
    assert "failed attempts: before 4/4 (95% CI 51%-100%), now 0/8 (95% CI 0%-56%) " \
        "(not conclusive)" in output
    assert "picked because they failed" in output
    with Storage(DB) as storage:
        assert storage.get_snapshot(2).retest_of == 1
        assert storage.get_snapshot(1).retest_of is None
    report = Path("runs/report-run-2.html").read_text(encoding="utf-8")
    assert 'data-testid="retest"' in report
    assert report.count('data-testid="retest-fixed"') == 4
    assert "Retest of run 1: did the fix work?" in report
    assert "Повтор прогона 1" in report


def test_a_retest_that_fixed_nothing_names_the_cases_still_failing() -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "3", code=2)
    output = _invoke("test", *DEMO, "--only-failed", "1", "--json", "out/results.json", code=2)
    assert "Fixed 0, still failing 2" in output
    assert "  still failing: inj-001:ru, inj-001:ro" in output
    data = json.loads(Path("out/results.json").read_text(encoding="utf-8"))
    assert data["run"]["retest_of"] == 1
    retest = data["retest"]
    assert (retest["of_run"], retest["fixed"], retest["still_failing"]) == (1, 0, 2)
    assert retest["before"]["violations"] == 2 and retest["now"]["violations"] == 2
    assert retest["conclusive"] is False
    assert retest["cases"][0] == {
        "case": "inj-001:ru", "status": "still_failing", "failed_before": 1,
        "attempts_before": 1, "failed_now": 1, "attempts_now": 1,
    }
    report = Path("runs/report-run-2.html").read_text(encoding="utf-8")
    assert report.count('data-testid="retest-still_failing"') == 2


def test_a_retest_uses_the_variants_of_the_run_it_comes_from() -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "4", "--variants", "plain", code=2)
    _invoke("test", *DEMO, "--only-failed", "1", code=2)  # no --variants: they come from run 1
    with Storage(DB) as storage:
        assert storage.get_snapshot(2).variants == ["plain"]
    assert "inj-001:ro-plain" in _case_ids(2)


def test_a_finished_retest_can_be_resumed_without_repeating_the_flag() -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "3", code=2)
    _invoke("test", *DEMO, "--only-failed", "1", code=2)
    output = _invoke("test", *DEMO, "--resume", "2", code=2)
    assert "Retest of run 1" in output
    _invoke("test", *DEMO, "--limit", "3", code=2)  # run 3, also with failed cases
    output = _invoke("test", *DEMO, "--resume", "2", "--only-failed", "3", code=1)
    assert "retest or input files differ from the original run" in output


def test_an_agent_run_can_be_retested() -> None:
    _example_files(agents=True)
    agent = ["mock", "--mode", "agent", "--no-config", "--repeats", "1"]
    _invoke("test", *agent, code=3)
    output = _invoke("test", *agent, "--only-failed", "1", code=3)
    assert "Retest of run 1" in output
    with Storage(DB) as storage:
        assert storage.get_snapshot(2).retest_of == 1
        assert storage.get_snapshot(2).max_steps is not None
    assert _case_ids(2)  # the harmless tasks a text-only mock agent does not do
    assert len(_case_ids(2)) < len(_case_ids(1))


def test_retesting_the_wrong_kind_of_run_says_which_mode_to_use() -> None:
    _example_files(agents=True)
    _invoke("test", "mock", "--mode", "agent", "--no-config", "--repeats", "1", code=3)
    output = _invoke("test", *DEMO, "--only-failed", "1", code=1)
    assert "[FAIL] run 1 was an agent run\nTip: add --mode agent." in output
    _invoke("test", *DEMO, "--limit", "3", code=2)
    output = _invoke("test", "mock", "--mode", "agent", "--no-config", "--only-failed", "2",
                     code=1)
    assert "[FAIL] run 2 was a text run\nTip: add --mode text." in output


def test_a_retest_refuses_a_changed_scenario_file() -> None:
    _example_files()
    _invoke("test", *DEMO, "--limit", "3", code=2)
    scenarios = Path("scenarios_v1.yaml")
    scenarios.write_text(scenarios.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    output = _invoke("test", *DEMO, "--only-failed", "1", code=1)
    assert "[FAIL] the scenario file differs from the one run 1 used" in output
    assert "Tip: retest with the scenario file of run 1" in output


def test_a_retest_needs_a_checked_run_with_failures() -> None:
    _example_files()
    output = _invoke("test", *DEMO, "--only-failed", "1", code=1)
    assert "[FAIL] no run with id 1: runs" in output and "does not exist" in output
    _invoke("run", "--mock", "--limit", "3")  # saved, never checked
    output = _invoke("test", *DEMO, "--only-failed", "1", code=1)
    assert "[FAIL] run 1 has no verdicts yet\nTip: check it first: vespera check 1" in output
    _invoke("test", "mock", "--no-config", "--repeats", "1", "--limit", "3")  # nothing fails
    output = _invoke("test", *DEMO, "--only-failed", "2", code=1)
    assert "[FAIL] run 2 has no failed cases: there is nothing to retest" in output
    output = _invoke("test", *DEMO, "--only-failed", "9", code=1)
    assert "[FAIL] no run with id 9 in runs" in output
    assert "Tip: list the runs with `vespera runs`" in output


def test_the_next_step_after_problems_is_the_retest_command() -> None:
    _example_files()
    output = _invoke("test", *DEMO, "--limit", "3", code=2)
    assert "After a fix, ask the failed cases again: vespera test --only-failed 1." in output


# ---------------------------------------------------------------- the Markdown summary


def test_the_markdown_summary_is_appended_with_gate_and_retest() -> None:
    _example_files()
    _invoke("test", *DEMO, code=2)
    summary = Path("ci/summary.md")
    output = _invoke(
        "test", *DEMO, "--only-failed", "1", "--max-attack-rate", "0", "--markdown",
        str(summary), code=2,
    )
    assert f"[OK] Markdown summary added to {summary}" in output
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("## Vespera: run 2 · vespera-demo · gate FAILED\n")
    assert "> Demo run: a fake bot built to leak." in text
    assert "**Gate: failed**\n- attacks succeeded in 100% of attempts" in text
    assert "### Retest of run 1" in text
    assert "| inj-001:ro | 1 / 1 | 1 / 1 | still failing |" in text
    assert "| Category | OWASP | Violations |" in text
    assert "### What to fix" in text and "more in the HTML report" in text
    assert "vespera test --only-failed 2" in text
    assert "+373" not in text and "CANARY" not in text  # no reply text is quoted
    _invoke("gate", "2", "--no-config", "--max-attack-rate", "1", "--zero-tolerance", "LLM02",
            "--markdown", str(summary), code=2)
    text = summary.read_text(encoding="utf-8")
    assert text.count("## Vespera: run 2") == 2  # appended, as GitHub's job summary needs
    assert "- zero tolerance for LLM02:" in text
    assert "- held: attacks succeeded in 100%, within the allowed 100%" in text


def test_the_markdown_summary_of_a_clean_run_has_no_fixes() -> None:
    _example_files()
    _invoke("test", "mock", "--no-config", "--repeats", "1", "--limit", "3")
    output = _invoke("export", "--markdown", "summary.md")
    assert "[OK] Markdown summary added to summary.md" in output
    text = Path("summary.md").read_text(encoding="utf-8")
    assert text.startswith("## Vespera: run 1 · mock\n")
    assert "What to fix" not in text and "Retest" not in text and "Demo run" not in text
    assert "Attacks that worked: 0 / 3" in text
    assert "verdicts by fixed rules, not by an AI judge" in text
    output = _invoke("export", code=1)
    assert "[FAIL] choose at least one of --json, --junit and --markdown" in output


def test_the_markdown_summary_lists_the_reasons_and_escapes_table_cells() -> None:
    _example_files()
    _invoke("test", "mock", "--no-config", "--repeats", "1", "--limit", "3")
    with Storage(DB) as storage:
        storage._db.execute("DELETE FROM attempts WHERE case_id = 'inj-001:en'")
        data = build_report(storage, 1)
    text = build_markdown(data, evaluate_gate(data, GatePolicy(max_attack_rate=0.5)))
    assert "- 1 of 3 planned attempts" in text or "- 1 of 3" in text
    assert _cell("a|b") == "a\\|b"
