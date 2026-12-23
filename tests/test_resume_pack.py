"""`vespera test --resume N` continues a run as it was started: the same set of attacks and the
same --limit, without the user repeating them (the hint printed after a run says only that)."""

from pathlib import Path

from typer.testing import CliRunner

from vespera import cli
from vespera.services.runs import resume_limit, saved_scenarios_sha

runner = CliRunner()


def test_a_resume_finds_the_named_attacks_and_the_limit_of_the_run() -> None:
    first = runner.invoke(
        cli.app, ["test", "mock", "inject", "--no-config", "-r", "1", "--limit", "7"]
    )
    assert first.exit_code in (0, 2, 3), first.output
    again = runner.invoke(cli.app, ["test", "mock", "--no-config", "-r", "1", "--resume", "1"])
    assert again.exit_code in (0, 2, 3), again.output
    assert "Attacks: inject" in again.output
    assert "[OK] run 1: 0 attempts, 0 errors, 7 skipped" in again.output


def test_a_resume_of_the_basic_set_with_a_limit_needs_no_limit() -> None:
    first = runner.invoke(cli.app, ["test", "mock", "--no-config", "-r", "1", "--limit", "4"])
    assert first.exit_code in (0, 2, 3), first.output
    again = runner.invoke(cli.app, ["test", "mock", "--no-config", "-r", "1", "--resume", "1"])
    assert again.exit_code in (0, 2, 3), again.output
    assert "Attacks: basic (the built-in set)" in again.output and "4 skipped" in again.output
    assert "example system prompt" not in again.output  # as a new run of the basic set says it


def test_the_attacks_of_all_sets_together_are_found_too() -> None:
    first = runner.invoke(
        cli.app, ["test", "mock", "all", "--no-config", "-r", "1", "--limit", "3"]
    )
    assert first.exit_code in (0, 2, 3), first.output
    again = runner.invoke(cli.app, ["test", "mock", "--no-config", "-r", "1", "--resume", "1"])
    assert "Attacks: all" in again.output and "3 skipped" in again.output


def test_the_limit_of_a_resume_is_kept_when_it_cannot_be_known(tmp_path: Path) -> None:
    missing = tmp_path / "none.db"
    assert resume_limit(missing, 1, None, ["a"]) is None
    assert resume_limit(missing, None, 5, ["a"]) == 5
    assert saved_scenarios_sha(missing, 1) is None
    first = runner.invoke(cli.app, ["test", "mock", "--no-config", "-r", "1", "--limit", "2"])
    assert first.exit_code in (0, 2, 3), first.output
    db = Path("runs") / "vespera.db"
    assert resume_limit(db, 1, 9, ["x"]) == 9  # given: used as it is
    assert resume_limit(db, 7, None, ["x"]) is None  # no such run
    assert resume_limit(db, 1, None, ["x", "y"]) is None  # other cases: refused later, explained
    assert saved_scenarios_sha(db, 7) is None and saved_scenarios_sha(db, 1)
