from typer.testing import CliRunner

from vespera import __version__
from vespera.cli import app
from vespera.doctor import CheckStatus, all_required_ok, check_ollama, check_python
from vespera.services import readiness

runner = CliRunner()


def test_python_new_enough_is_ok() -> None:
    assert check_python((3, 12)).ok


def test_python_too_old_fails() -> None:
    result = check_python((3, 10))
    assert not result.ok
    assert "3.12" in result.detail


def test_ollama_unreachable_is_not_ok_and_not_required() -> None:
    result = check_ollama(url="http://127.0.0.1:9", timeout=0.2)
    assert not result.ok
    assert not result.required


def test_missing_optional_check_does_not_break_required_ok() -> None:
    results = [
        CheckStatus("python", True, "ok", required=True),
        CheckStatus("ollama", False, "down", required=False),
    ]
    assert all_required_ok(results)


def test_failed_required_check_breaks_required_ok() -> None:
    results = [CheckStatus("python", False, "old", required=True)]
    assert not all_required_ok(results)


def test_version_command_prints_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_doctor_in_an_empty_folder_is_ready_and_names_the_next_step() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert f"[OK]   Vespera {__version__}, Python" in result.output
    assert "[INFO] no vespera.yaml: vespera test takes the built-in scenarios" in result.output
    assert "Ollama" not in result.output and "Studio" not in result.output
    assert "Ready: yes. Next: vespera test demo" in result.output


def test_doctor_exits_with_1_when_python_is_too_old(monkeypatch) -> None:
    monkeypatch.setattr(readiness, "check_python", lambda: check_python((3, 10)))
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "[FAIL] Vespera" in result.output and "(need 3.12+)" in result.output
    assert "Ready: no. Next: install Python 3.12 or newer" in result.output
