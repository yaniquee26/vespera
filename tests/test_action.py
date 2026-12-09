"""The GitHub Action in action.yml: its shape and its safety rules.

The action itself runs in CI (the `action` job of ci.yml) against the demo bot; these tests keep
the file honest between such runs.
"""

from pathlib import Path
from typing import Any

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
    assert 'vespera test $VESPERA_ARGS --markdown "$summary"' in script
    assert '>> "$GITHUB_STEP_SUMMARY"' in script
    assert 'exit "$code"' in script
    assert "set -f" in script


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
