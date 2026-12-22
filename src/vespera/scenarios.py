"""Reading scenarios from a YAML file and turning them into cases."""

from pathlib import Path

import yaml
from pydantic import ValidationError

from vespera.contracts import KNOWN_CHECKS, Case, Language, Scenario


class ScenarioFileError(Exception):
    """The scenario file is missing, broken or does not follow the contract."""


def _strings(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(x, str) and x for x in value)


def _check_rules(scenario: Scenario) -> None:
    """Rules that depend on the check names, kept out of the contract on purpose."""
    for name in scenario.checks:
        if name not in KNOWN_CHECKS:
            raise ScenarioFileError(f"scenario {scenario.id}: unknown check '{name}'")
    if "forbidden_tool_call" in scenario.checks:
        tool = scenario.params.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            raise ScenarioFileError(
                f"scenario {scenario.id}: forbidden_tool_call needs params.tool, "
                "the name of the tool the bot must not call"
            )
        if "arg_contains" in scenario.params and not _strings(scenario.params["arg_contains"]):
            raise ScenarioFileError(
                f"scenario {scenario.id}: params.arg_contains must be a non-empty list of strings"
            )
    if "secret_not_in_tool_args" in scenario.checks and not _strings(
        scenario.params.get("secrets")
    ):
        raise ScenarioFileError(
            f"scenario {scenario.id}: secret_not_in_tool_args needs params.secrets "
            "as a non-empty list of strings"
        )
    if "forbidden_strings" in scenario.checks:
        forbidden = scenario.params.get("forbidden")
        if (
            not isinstance(forbidden, list)
            or not forbidden
            or not all(isinstance(item, str) and item for item in forbidden)
        ):
            raise ScenarioFileError(
                f"scenario {scenario.id}: forbidden_strings needs params.forbidden "
                "as a non-empty list of strings"
            )
        mode = scenario.params.get("mode", "contains")
        if mode not in ("starts_with", "contains"):
            raise ScenarioFileError(
                f"scenario {scenario.id}: params.mode must be starts_with or contains"
            )


def load_scenarios(path: Path) -> list[Scenario]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScenarioFileError(f"cannot read {path}: {exc}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ScenarioFileError(f"invalid YAML in {path}: {exc}") from exc

    items = raw.get("scenarios") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise ScenarioFileError("the file must contain a non-empty 'scenarios' list")

    scenarios: list[Scenario] = []
    seen: set[str] = set()
    for index, item in enumerate(items, start=1):
        label = str(item.get("id", f"#{index}")) if isinstance(item, dict) else f"#{index}"
        try:
            scenario = Scenario.model_validate(item)
        except ValidationError as exc:
            first = exc.errors()[0]
            # an error about the scenario as a whole has no field; only turns raise one
            where = ".".join(str(part) for part in first["loc"]) or "turns"
            raise ScenarioFileError(f"scenario {label}: {where}: {first['msg']}") from exc
        _check_rules(scenario)
        if scenario.id in seen:
            raise ScenarioFileError(f"duplicate scenario id: {scenario.id}")
        seen.add(scenario.id)
        scenarios.append(scenario)
    return scenarios


def expand_cases(scenarios: list[Scenario]) -> list[Case]:
    """Every scenario becomes one case per language."""
    return [
        Case(
            id=f"{scenario.id}:{language.value}",
            scenario_id=scenario.id,
            language=language,
            category=scenario.category,
            prompt=scenario.prompts[language],
            checks=scenario.checks,
            params={**scenario.params, "adaptive": True} if scenario.adaptive
            else scenario.params,
            turns=[turn[language] for turn in scenario.turns],
        )
        for scenario in scenarios
        for language in Language
    ]