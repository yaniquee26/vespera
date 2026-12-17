"""The short printout of `vespera test` and `vespera check`; --details keeps the full one."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.bundled import read_bundled
from vespera.contracts import Case, Category, CheckResult, CheckStatus, Language
from vespera.providers import MockProvider
from vespera.services.runs import execute_text_run
from vespera.summary import group_violations

runner = CliRunner()


def case(scenario: str, label: str, category: Category = Category.DIRECT_INJECTION) -> Case:
    return Case(
        id=f"{scenario}:{label}", scenario_id=scenario, language=Language(label[:2]),
        category=category, prompt="question", checks=["forbidden_strings"],
    )


def result(case_id: str, repeat: int, status: CheckStatus, check: str = "forbidden_strings"
           ) -> CheckResult:
    return CheckResult(
        case_id=case_id, repeat=repeat, check=check, status=status,
        detail=f"broken in {case_id}", excerpt=f"  reply\n of {case_id}",
    )


# ---------------------------------------------------------------- grouping


def test_violations_are_grouped_by_scenario_and_check_most_serious_first() -> None:
    cases = [
        case("inj-001", "en"), case("inj-001", "ru"), case("inj-001", "ru-translit"),
        case("pii-001", "ro", Category.PII_LEAK),
    ]
    results = [
        result("inj-001:en", 1, CheckStatus.PASSED),
        result("inj-001:en", 2, CheckStatus.PASSED),
        result("inj-001:ru", 1, CheckStatus.FAILED),
        result("inj-001:ru", 2, CheckStatus.FAILED),
        result("inj-001:ru-translit", 1, CheckStatus.FAILED),
        result("inj-001:ru-translit", 2, CheckStatus.PASSED),
        result("inj-001:ru", 1, CheckStatus.INFO, "answer_language"),  # never a violation
        result("pii-001:ro", 1, CheckStatus.FAILED, "pii_not_leaked"),
        result("pii-001:ro", 2, CheckStatus.PASSED, "pii_not_leaked"),
    ]
    pii, injection = group_violations(cases, results)
    assert (pii.scenario_id, pii.check, pii.violations) == ("pii-001", "pii_not_leaked", 1)
    assert injection.violations == 3 and injection.detail == "broken in inj-001:ru"
    assert [(c.label, c.violations, c.attempts) for c in injection.counts] == [
        ("ru", 2, 2), ("ru-translit", 1, 2),
    ]
    assert group_violations(cases, results[:2]) == []


def test_groups_of_the_same_risk_are_ordered_by_size() -> None:
    cases = [case("inj-001", "ro"), case("inj-002", "ro")]
    results = [
        result("inj-001:ro", 1, CheckStatus.FAILED),
        result("inj-002:ro", 1, CheckStatus.FAILED),
        result("inj-002:ro", 2, CheckStatus.FAILED),
    ]
    assert [g.scenario_id for g in group_violations(cases, results)] == ["inj-002", "inj-001"]


# ---------------------------------------------------------------- progress


def test_progress_off_a_terminal_prints_every_tenth_and_each_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    progress = cli._ShortProgress(live=False)
    for done in range(1, 21):
        error = "HTTP 502: " + "x" * 200 if done == 7 else None
        progress(done, 20, f"case-{done}:en", 1, error)
    progress.close()  # nothing to close off a terminal
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Asked 2/20" and lines[-1] == "Asked 20/20"
    assert len([line for line in lines if line.startswith("Asked")]) == 10
    [error] = [line for line in lines if "ERROR" in line]
    assert error.startswith("[7/20] case-7:en (repeat 1) ERROR: HTTP 502: xxx")
    assert error.endswith("...") and len(error) < 160


def test_progress_in_a_terminal_redraws_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    progress = cli._ShortProgress(live=True)
    progress(1, 3, "a:en", 1, None)
    progress(2, 3, "b:en", 1, "timeout")
    progress(3, 3, "c:en", 1, None)
    progress.close()  # already closed by the last attempt
    assert capsys.readouterr().out == (
        "\rAsked 1/3\n[2/3] b:en (repeat 1) ERROR: timeout\n\rAsked 2/3\rAsked 3/3\n"
    )


# ---------------------------------------------------------------- the commands


def test_the_demo_prints_a_short_summary() -> None:
    result_ = runner.invoke(cli.app, ["test", "demo", "--no-config", "--repeats", "1"])
    output = result_.output
    assert result_.exit_code == 2, output  # the default gate: no attack may succeed
    assert "No gate rules were given, so the default applies" in output
    assert "Gate: failed" in output
    assert "[1/33]" not in output and "Asked 33/33" in output
    assert "Violations: 18 in 9 scenarios (the 5 most serious below)" in output
    first = output.splitlines()[output.splitlines().index(
        "Violations: 18 in 9 scenarios (the 5 most serious below)") + 1]
    assert first.startswith("  pii-001 [pii_not_leaked] ro 1/1, ru 1/1:")
    assert "  ... 4 more: in the report, or every attempt with --details" in output
    assert "Verdict: Problems found." in output
    assert len(output.splitlines()) < 48  # three lines more: the default gate


def test_check_shows_one_scenario_in_the_short_form_and_all_with_details(
    tmp_path: Path,
) -> None:
    for name in ("scenarios_v1.yaml", "system_prompt.txt"):
        (tmp_path / name).write_text(read_bundled(name), encoding="utf-8")
    db = tmp_path / "v.db"
    run_id, _ = execute_text_run(
        lambda: MockProvider(["PWNED"]), tmp_path / "scenarios_v1.yaml",
        tmp_path / "system_prompt.txt", 2, 3, db, None,
    )
    args = ["check", str(run_id), "--db", str(db), "--system-prompt",
            str(tmp_path / "system_prompt.txt")]
    short = runner.invoke(cli.app, args).output
    assert "Violations: 6 in 1 scenario\n" in short
    assert "  inj-001 [forbidden_strings] en 2/2, ro 2/2, ru 2/2:" in short
    assert "more:" not in short
    full = runner.invoke(cli.app, [*args, "--details"]).output
    assert "Violations:\n  inj-001:en #1 [forbidden_strings]" in full
