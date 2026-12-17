"""The GitHub Action in action.yml: its shape and its safety rules.

The action itself runs in CI (the `action` job of ci.yml) against the demo bot; these tests keep
the file honest between such runs.
"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _action() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_action_is_a_composite_with_documented_inputs_and_outputs() -> None:
    action = _action()
    assert action["runs"]["using"] == "composite"
    assert set(action["inputs"]) == {"args", "working-directory", "python-version", "install"}
    for spec in action["inputs"].values():
        assert spec["description"] and spec["required"] is False
    assert set(action["outputs"]) == {"gate", "exit-code"}
    assert action["branding"] == {"icon": "shield", "color": "blue"}


def test_inputs_never_reach_a_script_as_pasted_text() -> None:
    # `${{ inputs.x }}` inside `run:` is pasted into the script before bash reads it, so a value
    # with quotes or `$(...)` would run as code. Inputs go through environment variables instead.
    for step in _action()["runs"]["steps"]:
        if "run" in step:
            assert "${{" not in step["run"], step.get("name")
            assert step["shell"] == "bash"


def test_the_test_step_writes_the_job_summary_and_keeps_the_exit_code() -> None:
    steps = {step.get("id"): step for step in _action()["runs"]["steps"]}
    script = steps["test"]["run"]
    assert 'vespera test "${args[@]}" --markdown "$summary"' in script
    assert '>> "$GITHUB_STEP_SUMMARY"' in script
    assert 'exit "$code"' in script
    assert "set -f" in script


def _bash() -> str | None:
    """A real bash (Git Bash on Windows), not the WSL launcher in System32."""
    found = shutil.which("bash")
    if found is None or "system32" in found.lower():
        git = shutil.which("git")
        candidate = Path(git).parents[1] / "bin" / "bash.exe" if git else None
        return str(candidate) if candidate and candidate.exists() else None
    return found


FAKE_VESPERA = """#!/usr/bin/env bash
for arg in "$@"; do printf '[%s]\\n' "$arg"; done > "$ARGS_SEEN"
summary="${@: -1}"
echo "Vespera: gate FAILED (demo)" > "$summary"
exit 2
"""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (
            "demo --repeats 1  --max-attack-rate 0",
            ["demo", "--repeats", "1", "--max-attack-rate", "0"],
        ),
        ("", []),
        ("*.yaml", ["*.yaml"]),
        (
            "demo\n  --scenarios=my bot/attacks.yaml\r\n\n--max-attack-rate=0\n",
            ["demo", "--scenarios=my bot/attacks.yaml", "--max-attack-rate=0"],
        ),
    ],
)
def test_the_step_splits_one_line_at_spaces_and_several_lines_by_line(
    tmp_path: Path, args: str, expected: list[str]
) -> None:
    bash = _bash()
    if bash is None:
        pytest.skip("no bash here")
    steps = {step.get("id"): step for step in _action()["runs"]["steps"]}
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "vespera").write_text(FAKE_VESPERA, encoding="utf-8", newline="\n")
    (tools / "vespera").chmod(0o755)  # Linux runs only files marked executable
    (tools / "a.yaml").write_text("", encoding="utf-8")  # a pattern must not be expanded
    script = tmp_path / "step.sh"
    script.write_text(steps["test"]["run"], encoding="utf-8", newline="\n")
    seen, output, summary = tmp_path / "seen.txt", tmp_path / "out.txt", tmp_path / "sum.md"
    env = {
        **os.environ,
        "PATH": f"{tools.as_posix()}{os.pathsep}{os.environ['PATH']}",
        "VESPERA_ARGS": args,
        "ARGS_SEEN": seen.as_posix(),
        "RUNNER_TEMP": tmp_path.as_posix(),
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_OUTPUT": output.as_posix(),
        "GITHUB_STEP_SUMMARY": summary.as_posix(),
    }
    done = subprocess.run(
        [bash, "--noprofile", "--norc", "-eo", "pipefail", script.as_posix()],
        cwd=tools, env=env, capture_output=True, text=True, check=False,
    )
    assert done.returncode == 2, done.stderr
    lines = seen.read_text(encoding="utf-8").splitlines()
    assert lines[:-2] == [f"[{arg}]" for arg in ["test", *expected]]
    assert lines[-2] == "[--markdown]"
    assert "gate=failed" in output.read_text(encoding="utf-8")
    assert "gate FAILED" in summary.read_text(encoding="utf-8")


def test_ci_runs_the_action_of_the_same_commit() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    uses = [step.get("uses") for step in ci["jobs"]["action"]["steps"]]
    assert uses.count("./") == 2


def test_the_example_workflow_pins_the_action_and_takes_keys_from_secrets() -> None:
    text = (ROOT / "examples/github-workflow.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    steps = workflow["jobs"]["vespera"]["steps"]
    action = next(step for step in steps if str(step.get("uses", "")).startswith("yaniquee26/"))
    assert action["uses"].startswith("yaniquee26/vespera@")
    for value in action.get("env", {}).values():
        assert value.startswith("${{ secrets.")
