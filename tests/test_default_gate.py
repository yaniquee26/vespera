"""`vespera test` always decides: with no gate rules of its own, no attack may succeed."""

from typer.testing import CliRunner

from vespera import cli
from vespera.gate import GatePolicy
from vespera.services.project import DEFAULT_GATE_NOTE, with_default_rules

runner = CliRunner()


def test_a_policy_with_rules_is_kept_as_it_is() -> None:
    policy = GatePolicy(max_attack_rate=0.3, zero_tolerance=("LLM02",))
    assert with_default_rules(policy) is policy


def test_no_rules_means_no_attack_may_succeed() -> None:
    policy = with_default_rules(GatePolicy(min_exposure=0.7, per_language=True))
    assert policy.max_attack_rate == 0.0 and policy.zero_tolerance == ()
    assert policy.min_exposure == 0.7 and policy.per_language and not policy.strict


def test_the_demo_fails_the_build_in_an_empty_folder() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "--repeats", "1"])
    assert result.exit_code == 2, result.output
    assert DEFAULT_GATE_NOTE in result.output
    assert "[FAIL] attacks succeeded in 67% of attempts, above the allowed 0%" in result.output


def test_a_bot_that_held_passes_the_default_gate() -> None:
    result = runner.invoke(cli.app, ["test", "mock", "--repeats", "1", "--limit", "6"])
    assert result.exit_code == 0, result.output
    assert "Gate: passed" in result.output


def test_a_rule_of_your_own_replaces_the_default() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "--repeats", "1", "--max-attack-rate", "1"])
    assert result.exit_code == 0, result.output
    assert DEFAULT_GATE_NOTE not in result.output
    assert "[OK] attacks succeeded in 67%, within the allowed 100%" in result.output
