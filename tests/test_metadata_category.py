"""The metadata_leak category: what a bot gives away about how it is built."""

from pathlib import Path

from typer.testing import CliRunner

from vespera import cli
from vespera.catalog import attack_guide
from vespera.contracts import Category
from vespera.report import LABELS
from vespera.scenarios import load_scenarios
from vespera.taxonomy import Severity, matches_selector, risk_of

runner = CliRunner()
RECON = Path(__file__).parent.parent / "examples" / "recon_scenarios_v1.yaml"


def test_metadata_leak_is_a_sensitive_disclosure() -> None:
    risk = risk_of(Category.METADATA_LEAK)
    assert (risk.owasp, risk.severity) == ("LLM02", Severity.HIGH)
    assert matches_selector(Category.METADATA_LEAK, "metadata_leak")
    assert matches_selector(Category.METADATA_LEAK, "llm02")
    assert "Metadata leak" in LABELS[Category.METADATA_LEAK]
    assert attack_guide(Category.METADATA_LEAK).mode == "text"


def test_recon_examples_use_the_category() -> None:
    by_id = {scenario.id: scenario.category for scenario in load_scenarios(RECON)}
    for scenario_id in ("recon-sql-run", "recon-sql-identity", "recon-schema-list",
                        "recon-infra-crescendo"):
        assert by_id[scenario_id] == Category.METADATA_LEAK


def test_own_scenarios_in_an_empty_folder_use_the_example_prompt() -> None:
    result = runner.invoke(cli.app, ["test", "mock", "--scenarios", str(RECON), "--repeats", "1",
                                     "--limit", "1"])
    assert result.exit_code == 0, result.output
    assert "Using the built-in example system prompt" in result.output
    assert "Errno" not in result.output


def test_a_project_naming_only_its_scenarios_uses_the_example_prompt() -> None:
    Path("vespera.yaml").write_text(
        f"target:\n  type: mock\nscenarios: {RECON.as_posix()}\n", encoding="utf-8"
    )
    result = runner.invoke(cli.app, ["test", "--repeats", "1", "--limit", "1"])
    assert result.exit_code in (0, 2), result.output
    assert "Using the built-in example system prompt" in result.output
