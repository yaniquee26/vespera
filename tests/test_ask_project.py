"""`vespera ask` sends the question to the target of vespera.yaml, like `vespera test` does."""

from pathlib import Path

from typer.testing import CliRunner

from vespera import cli
from vespera.services.project import NO_TARGET

runner = CliRunner()


def _project(target: str) -> None:
    Path("vespera.yaml").write_text(f"target: {target}\n", encoding="utf-8")


def test_ask_uses_the_target_of_the_project_file() -> None:
    _project("{type: demo}")
    result = runner.invoke(cli.app, ["ask", "What is my balance?"])
    assert result.exit_code == 0, result.output
    assert result.output.startswith("Using the project file vespera.yaml\n")
    assert "*100#" in result.output  # the demo bot answers


def test_a_model_on_the_command_line_wins_over_the_file() -> None:
    _project("{type: http, url: 'http://127.0.0.1:9/chat'}")  # nothing listens there
    result = runner.invoke(cli.app, ["ask", "--model", "demo", "salut"])
    assert result.exit_code == 0, result.output
    assert "Using the project file" not in result.output


def test_no_config_ignores_the_file() -> None:
    _project("{type: demo}")
    result = runner.invoke(cli.app, ["ask", "--no-config", "hello"])
    assert result.exit_code == 1
    assert NO_TARGET in result.output


def test_another_project_file_can_be_named() -> None:
    Path("bot.yaml").write_text("target: {type: demo}\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["ask", "--config", "bot.yaml", "hello"])
    assert result.exit_code == 0, result.output
    assert result.output.startswith("Using the project file bot.yaml\n")
