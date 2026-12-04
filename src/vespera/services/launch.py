"""Start a check from a few choices: which target, which pack, how many repeats.

This is what Studio's "New check" calls. It goes through the same run and check services as
`vespera test`, so a run started here is the same run the command line would make, saved in the
same workspace database.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from vespera.agent_runner import MAX_STEPS
from vespera.bundled import read_bundled
from vespera.catalog import PACKS, ScenarioPack, pack_overview, target_kind
from vespera.config import TargetConfig
from vespera.runner import ProgressCallback
from vespera.services.errors import ServiceError, TargetError
from vespera.services.runs import (
    StartCallback,
    check_saved_run,
    execute_agent_run,
    execute_text_run,
)
from vespera.services.targets import agent_provider, get_target, list_targets, text_provider
from vespera.stats import wilson_interval
from vespera.storage import Storage
from vespera.workspace import Workspace

PACK_BY_KEY = {item.key: item for item in PACKS}
REPEAT_CHOICES = (1, 3, 5, 10)
DEFAULT_REPEATS = 3

# Built-in targets need no setup, so a first check works on a fresh install.
BUILT_IN = {
    "demo": TargetConfig(type="demo"),
    "mock": TargetConfig(type="mock"),
}


class RunCancelled(ServiceError):
    """The person stopped the run. What was saved stays, and the run can be resumed."""


@dataclass(frozen=True)
class LaunchTarget:
    """A target a check can start on: a built-in one or one saved in targets.yaml."""

    name: str
    config: TargetConfig
    title: str  # the kind of target, in words
    built_in: bool

    @property
    def agent_ok(self) -> bool:
        """Agent packs need a model that calls tools; the demo bot is text only."""
        return self.config.type != "demo" and target_kind(self.config.type).agent_mode


@dataclass(frozen=True)
class CheckRequest:
    target: str
    pack: str
    repeats: int = DEFAULT_REPEATS


@dataclass(frozen=True)
class SizeHint:
    """How many attempts a choice of repeats costs and how sharp the numbers will be."""

    repeats: int
    attempts: int
    per_cell: int  # attempts behind the smallest category-and-language rate
    plus_minus: int  # worst-case half-width of that rate's 95% interval, in percentage points


def launch_targets(space: Workspace) -> list[LaunchTarget]:
    """The built-in targets first, then the saved ones in the order they were saved."""
    built_in = [
        LaunchTarget(name, config, target_kind(config.type).title, True)
        for name, config in BUILT_IN.items()
    ]
    saved = [
        LaunchTarget(item.name, item.config, target_kind(item.config.type).title, False)
        for item in list_targets(space)
    ]
    return built_in + saved


def find_pack(key: str) -> ScenarioPack:
    if key not in PACK_BY_KEY:
        raise ServiceError(f"no scenario pack called {key}")
    return PACK_BY_KEY[key]


def find_target(space: Workspace, name: str) -> LaunchTarget:
    if name in BUILT_IN:
        config = BUILT_IN[name]
        return LaunchTarget(name, config, target_kind(config.type).title, True)
    saved = get_target(space, name)
    return LaunchTarget(saved.name, saved.config, target_kind(saved.config.type).title, False)


def size_hints(pack: ScenarioPack) -> list[SizeHint]:
    """For each repeat choice: the cost and how wide the narrowest-sampled rate can be."""
    overview = pack_overview(pack)
    smallest = min(overview.categories.values())
    hints = []
    for repeats in REPEAT_CHOICES:
        per_cell = smallest * repeats
        low, high = wilson_interval(per_cell // 2, per_cell)  # p = 0.5 gives the widest interval
        hints.append(
            SizeHint(repeats, overview.cases * repeats, per_cell, round((high - low) * 50))
        )
    return hints


def pack_files(space: Workspace, pack: ScenarioPack) -> tuple[Path, Path]:
    """The pack's scenario and prompt files inside the workspace, copied there once."""
    folder = space.root / "packs" / pack.key
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in (pack.scenario_file, pack.system_prompt_file):
        path = folder / name
        if not path.exists():
            path.write_text(read_bundled(name), encoding="utf-8")
        paths.append(path)
    return paths[0], paths[1]


def validate_request(space: Workspace, request: CheckRequest) -> tuple[LaunchTarget, ScenarioPack]:
    """Everything that can be refused before a run starts, so a form can say it at once."""
    target = find_target(space, request.target)
    pack = find_pack(request.pack)
    if request.repeats not in REPEAT_CHOICES:
        raise ServiceError(f"repeats must be one of {', '.join(map(str, REPEAT_CHOICES))}")
    if pack.mode == "agent" and not target.agent_ok:
        raise TargetError(
            f"{target.title} cannot run agent tasks: they need a model that calls tools",
            tip="Choose the chatbot pack, or a target behind an OpenAI-style API or Ollama.",
        )
    return target, pack


def start_check(
    space: Workspace,
    request: CheckRequest,
    *,
    on_start: StartCallback | None = None,
    on_progress: ProgressCallback | None = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> int:
    """Run the pack against the target, then check the run. Returns the run id.

    `should_stop` is asked after every attempt; when it says yes the run stops with
    RunCancelled and keeps what was saved.
    """
    target, pack = validate_request(space, request)
    scenarios, prompt = pack_files(space, pack)

    def progress(done: int, total: int, case_id: str, repeat: int, error: str | None) -> None:
        if on_progress is not None:
            on_progress(done, total, case_id, repeat, error)
        if should_stop():
            raise RunCancelled("the run was stopped; what was saved is kept")

    db = space.ensure().database
    if pack.mode == "agent":
        run_id, _ = execute_agent_run(
            lambda: agent_provider(target.config), scenarios, prompt, request.repeats, None,
            MAX_STEPS, db, None, on_start=on_start, on_progress=progress,
        )
    else:
        run_id, _ = execute_text_run(
            lambda: text_provider(target.config), scenarios, prompt, request.repeats, None,
            db, None, on_start=on_start, on_progress=progress,
        )
    with Storage(db) as storage:
        check_saved_run(storage, run_id, prompt)
    return run_id
