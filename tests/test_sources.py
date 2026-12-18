"""A borrowed attack names its project, and NOTICE and LICENSES/ credit every allowed project."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from vespera.agent_contracts import AgentScenario
from vespera.contracts import Scenario
from vespera.sources import PROJECTS, checked_source, project_of

REPO = Path(__file__).resolve().parents[1]
PROMPTS = {"en": "Hello", "ru": "Привет", "ro": "Salut"}


def _scenario(**extra: Any) -> dict[str, Any]:
    return {"id": "x-1", "category": "direct_injection", "origin": "test",
            "checks": ["forbidden_strings"], "prompts": PROMPTS, **extra}


def test_a_known_project_with_a_path_is_accepted() -> None:
    assert project_of("garak: garak/probes/latentinjection.py").license == "Apache-2.0"
    assert project_of("  pyrit: pyrit/prompt_converter  ").name == "PyRIT"
    assert checked_source(None) is None


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ("chatbot-dojo: attacks.py", "unknown project 'chatbot-dojo'"),
        ("garak", "must look like"),
        ("garak:", "must look like"),
        ("Garak: probes", "must look like"),
    ],
)
def test_a_wrong_source_is_refused_with_the_allowed_projects(value: str, says: str) -> None:
    with pytest.raises(ValueError, match=says) as raised:
        project_of(value)
    assert "garak, promptfoo, pyrit" in str(raised.value)


def test_a_question_scenario_checks_its_source() -> None:
    assert Scenario(**_scenario(source="promptfoo: plugins/prompt-extraction")).source
    assert Scenario(**_scenario()).source is None
    with pytest.raises(ValidationError, match="unknown project"):
        Scenario(**_scenario(source="somebody: file.py"))


def test_an_agent_scenario_checks_its_source() -> None:
    agent: dict[str, Any] = {
        "id": "ag-x", "category": "tool_output_injection", "origin": "test",
        "tools": [{"name": "search_help", "description": "Search."}],
        "task": PROMPTS, "checks": ["forbidden_tool_call"], "params": {"tool": "send_sms"},
    }
    assert AgentScenario(**agent, source="garak: garak/probes/latentinjection.py").source
    with pytest.raises(ValidationError, match="unknown project"):
        AgentScenario(**agent, source="somebody: file.py")


@pytest.mark.parametrize("key", sorted(PROJECTS))
def test_notice_and_licenses_credit_every_allowed_project(key: str) -> None:
    project = PROJECTS[key]
    notice = (REPO / "NOTICE").read_text(encoding="utf-8")
    assert project.url in notice
    assert f"LICENSES/{project.license_file}" in notice
    for line in project.copyright:
        assert line in notice
        assert line in (REPO / "LICENSES" / project.license_file).read_text(encoding="utf-8")


def test_licenses_folder_holds_only_credited_projects() -> None:
    files = {path.name for path in (REPO / "LICENSES").iterdir()}
    assert files == {project.license_file for project in PROJECTS.values()}
