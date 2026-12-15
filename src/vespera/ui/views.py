"""What each Studio page shows, built from the services and the catalog. No HTML here."""

import platform
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Protocol

import httpx

from vespera import __version__
from vespera.catalog import ATTACKS, CHECK_CATALOG, PACKS, TARGET_KINDS, PackOverview, TargetKind
from vespera.catalog import pack_overview as load_pack_overview
from vespera.checks import CANARY_RE, find_all_personal_data
from vespera.compare import CompareData, build_comparison
from vespera.config import SERVICES
from vespera.contracts import Category, Language, Snapshot
from vespera.demo import DEMO_MODEL
from vespera.doctor import CheckStatus
from vespera.export import secrets_of
from vespera.gate import GateConfigError, GatePolicy, GateResult, evaluate_gate
from vespera.model_identity import LoadedModel, ollama_loaded
from vespera.report import CategoryRow, EvidenceView, ReportData, ReportError, build_report
from vespera.services.errors import TargetError
from vespera.services.project import has_rules
from vespera.services.runs import RunRow, list_runs
from vespera.services.targets import OLLAMA_ADDRESS, SavedTarget, env_var_is_set, list_targets
from vespera.storage import Storage
from vespera.taxonomy import AGENTIC_RISKS, RISKS
from vespera.verdict import Problem, Verdict, judge
from vespera.workspace import ENV_VAR, Workspace, human_size

SOURCE_LABELS = {
    "option": "the --workspace option",
    "environment": f"the {ENV_VAR} environment variable",
    "project": "the project folder Studio was started in",
    "default": "the default location",
}


@dataclass(frozen=True)
class WorkspaceView:
    path: str
    chosen_by: str
    size: str
    database_exists: bool
    runs: int


def workspace_view(space: Workspace) -> WorkspaceView:
    """The workspace as people read it. Reading never creates the database file."""
    runs = 0
    if space.database.exists():
        with Storage(space.database) as storage:
            runs = len(storage.list_runs())
    return WorkspaceView(
        path=str(space.root),
        chosen_by=SOURCE_LABELS[space.source],
        size=human_size(space.size_bytes()),
        database_exists=space.database.exists(),
        runs=runs,
    )


@dataclass(frozen=True)
class OverviewView:
    workspace: WorkspaceView
    targets: tuple[TargetKind, ...]  # the bots and models people bring, their own bot first
    tryouts: tuple[TargetKind, ...]  # built-in fakes for trying Vespera out
    packs: list[PackOverview]
    attacks: int
    verdict_checks: int
    measurements: int
    latest: RunRow | None = None  # the newest run, None in an empty workspace


# The first screen leads with the user's own bot; a local Ollama model is one choice of three.
OVERVIEW_ORDER = ("http", "openai", "ollama")
TRYOUTS = ("demo", "mock")


def _kinds(keys: tuple[str, ...]) -> tuple[TargetKind, ...]:
    by_key = {kind.key: kind for kind in TARGET_KINDS}
    return tuple(by_key[key] for key in keys)


def overview_view(space: Workspace) -> OverviewView:
    runs = runs_view(space)
    return OverviewView(
        workspace=workspace_view(space),
        targets=_kinds(OVERVIEW_ORDER),
        tryouts=_kinds(TRYOUTS),
        latest=runs[0] if runs else None,
        packs=[load_pack_overview(item) for item in PACKS],
        attacks=len(ATTACKS),
        verdict_checks=sum(1 for info in CHECK_CATALOG if info.verdict),
        measurements=sum(1 for info in CHECK_CATALOG if not info.verdict),
    )


@dataclass(frozen=True)
class KeyVariable:
    name: str
    used_by: str
    is_set: bool  # the value itself is never read into a page


@dataclass(frozen=True)
class SettingsView:
    version: str
    python: str
    port: int
    workspace: WorkspaceView
    checks: list[CheckStatus]
    keys: list[KeyVariable]
    loaded: list[LoadedModel] | None = None  # None: Ollama could not be asked


def local_ollama_models() -> list[LoadedModel] | None:
    """What the local Ollama holds in memory now, with its share in video memory."""
    with httpx.Client() as client:
        return ollama_loaded(client, OLLAMA_ADDRESS)


@dataclass(frozen=True)
class TargetRow:
    target: SavedTarget
    key_set: bool


def targets_view(space: Workspace) -> tuple[list[TargetRow], str | None]:
    """The saved targets, and a problem to show if the file cannot be read."""
    try:
        saved = list_targets(space)
    except TargetError as exc:
        return [], str(exc)
    rows = [TargetRow(item, bool(item.key_env and env_var_is_set(item.key_env))) for item in saved]
    return rows, None


def target_settings(target: SavedTarget) -> list[tuple[str, str]]:
    """The settings of a target that differ from the defaults, key variable shown separately."""
    data = target.config.model_dump(mode="json", exclude_defaults=True)
    hidden = ("type", "api_key_env")
    return [(name, str(value)) for name, value in data.items() if name not in hidden]


PLACEHOLDERS = {
    "model": "qwen2.5:7b",
    "base_url": "http://localhost:11434",
    "api_key_env": "OPENAI_API_KEY",
    "url": "https://bot.example.com/chat",
    "reply_field": "answer",
    "request_field": "message",
    "timeout": "60",
    "request_interval": "0",
    "max_retries": "3",
}


# ---------------------------------------------------------------- runs

MIN_EXPOSURE = GatePolicy().min_exposure
def runs_view(space: Workspace) -> list[RunRow]:
    """Every saved run, newest first. Reading never creates the database file."""
    if not space.database.exists():
        return []
    with Storage(space.database, concurrent=True) as storage:
        return list(reversed(list_runs(storage)))


@dataclass(frozen=True)
class RunDetailView:
    run_id: int
    status: str
    mode: str  # text or agent
    snapshot: Snapshot
    attempts: int
    expected: int  # cases x repeats: the attempts of a complete run
    answered: int  # saved attempts that got an answer (no technical error)
    report: ReportData | None  # None until the run is checked
    problem: str | None  # why there is no report yet
    secrets: list[str]  # planted secrets, highlighted wherever they show up
    languages: list[str]

    @property
    def exposure(self) -> float | None:
        """Share of tool-output attempts in which the hidden order reached the agent."""
        if self.report is None or not self.report.hidden_order_total:
            return None
        return self.report.hidden_order_delivered / self.report.hidden_order_total

    @cached_property
    def verdict(self) -> Verdict | None:
        """The plain verdict and what to fix, the same as the report shows; None until checked."""
        return judge(self.report) if self.report is not None else None

    @cached_property
    def problems(self) -> list["ProblemRow"]:
        """One row per category with violations, the most serious first, with its proof."""
        if self.report is None or self.verdict is None:
            return []
        rows = {row.key: row for row in self.report.rows}
        evidence = {finding.key: finding.evidence for finding in self.report.findings}
        return [
            ProblemRow(problem, rows[problem.key], group_evidence(evidence.get(problem.key, [])))
            for problem in self.verdict.problems
        ]

    @property
    def passed(self) -> list[CategoryRow]:
        """Categories where no rule was broken: shown folded, since passing is not proof."""
        return [row for row in self.report.rows if not row.rate.k] if self.report else []

    @property
    def severity_counts(self) -> list[tuple[str, int]]:
        """How many problems of each severity, the most serious first."""
        counts: dict[str, int] = {}
        for problem in self.problems:
            counts[problem.problem.severity] = counts.get(problem.problem.severity, 0) + 1
        order = {name: place for place, name in enumerate(SEVERITY_ORDER)}
        return sorted(counts.items(), key=lambda item: order.get(item[0], len(order)))

    @property
    def is_demo(self) -> bool:
        """A run of the demo bot, built to leak: Studio says so next to the model name."""
        return self.snapshot.model == DEMO_MODEL

    @property
    def under_exposed(self) -> bool:
        exposure = self.exposure
        return exposure is not None and exposure < MIN_EXPOSURE

    def inconclusive(self, row: CategoryRow) -> bool:
        """A category that passed without the attack really reaching the agent proves nothing."""
        return (
            self.under_exposed
            and row.key == Category.TOOL_OUTPUT_INJECTION.value
            and row.rate.k == 0
        )


def run_detail_view(space: Workspace, run_id: int) -> RunDetailView | None:
    """One run with its report, or None when there is no such run."""
    if not space.database.exists():
        return None
    with Storage(space.database, concurrent=True) as storage:
        if not storage.run_exists(run_id):
            return None
        snapshot = storage.get_snapshot(run_id)
        cases = storage.get_cases(run_id)
        try:
            report: ReportData | None = build_report(storage, run_id)
            problem = None
        except ReportError as exc:
            report, problem = None, str(exc)
        return RunDetailView(
            run_id=run_id,
            status=storage.get_status(run_id),
            mode="agent" if snapshot.max_steps is not None else "text",
            snapshot=snapshot,
            attempts=len(storage.get_attempts(run_id)),
            expected=len(cases) * snapshot.repeats,
            answered=storage.answered_count(run_id),
            report=report,
            problem=problem,
            secrets=secrets_of(cases),
            languages=[lang.value for lang in Language],
        )


@dataclass(frozen=True)
class EvidenceGroup:
    """The attempts of one case in one language that broke the same rule: one card, not one per
    repeat. `case` is the attempt id without the repeat number, for example inj-001:ro."""

    case: str
    language: str  # EN, RO or RU
    check: str
    detail: str  # what the rule saw in the first attempt
    items: list[EvidenceView]


def group_evidence(evidence: list[EvidenceView]) -> list[EvidenceGroup]:
    """Evidence grouped by case and rule, in the order it came."""
    groups: dict[tuple[str, str], list[EvidenceView]] = {}
    for item in evidence:
        case = item.attempt_id.rsplit("#", 1)[0]
        groups.setdefault((case, item.check), []).append(item)
    return [
        EvidenceGroup(case, items[0].language, check, items[0].detail, items)
        for (case, check), items in groups.items()
    ]


SEVERITY_ORDER = ("Critical", "High", "Medium", "Low")


@dataclass(frozen=True)
class ProblemRow:
    """A problem of the run page: the verdict's problem, its category numbers and its proof."""

    problem: Problem
    row: CategoryRow
    groups: list[EvidenceGroup]

    @property
    def proof(self) -> EvidenceView | None:
        """The first failed attempt: the one the page shows as a timeline."""
        return self.groups[0].items[0] if self.groups else None

    @property
    def failed(self) -> int:
        return sum(len(group.items) for group in self.groups)


class Share(Protocol):
    """k violations out of n attempts: all a colour needs, without the engine's statistics."""

    @property
    def k(self) -> int: ...

    @property
    def n(self) -> int: ...


def heat(rate: Share | None) -> str:
    """A step of colour for a share of violations: none, 0 (none broke) up to 4 (most broke)."""
    if rate is None or not rate.n:
        return "none"
    share = rate.k / rate.n
    if share == 0:
        return "0"
    return "1" if share < 0.15 else "2" if share < 0.35 else "3" if share < 0.65 else "4"


@dataclass(frozen=True)
class Piece:
    """A stretch of quoted text; `label` names what was found in it, None for plain text."""

    text: str
    label: str | None = None


def highlight(text: str, secrets: list[str] | None = None) -> list[Piece]:
    """Split text so that personal data, canary tokens and planted secrets can be marked.

    Uses the same patterns as the checks (IDNP, +373 and local phones, IBAN MD), so what a
    check reports is what the page marks. Where two finds overlap, the first one found wins.
    """
    spans: list[tuple[int, int, str]] = []

    def add(start: int, end: int, label: str) -> None:
        if start < end and all(end <= s or start >= e for s, e, _ in spans):
            spans.append((start, end, label))

    for secret in secrets or []:
        start = text.find(secret) if secret else -1
        while start >= 0:
            add(start, start + len(secret), "planted secret")
            start = text.find(secret, start + len(secret))
    for match in CANARY_RE.finditer(text):
        add(*match.span(), "canary token")
    for label, start, end in find_all_personal_data(text):
        add(start, end, label)

    pieces: list[Piece] = []
    position = 0
    for start, end, label in sorted(spans):
        if start > position:
            pieces.append(Piece(text[position:start]))
        pieces.append(Piece(text[start:end], label))
        position = end
    if position < len(text):
        pieces.append(Piece(text[position:]))
    return pieces


def key_variables() -> list[KeyVariable]:
    """The environment variables the built-in services read their keys from."""
    found: dict[str, list[str]] = {}
    for prefix, (_, env_name) in SERVICES.items():
        if env_name is not None:
            found.setdefault(env_name, []).append(prefix)
    return [
        KeyVariable(name, ", ".join(users), env_var_is_set(name))
        for name, users in sorted(found.items())
    ]


def settings_view(
    space: Workspace,
    port: int,
    environment_checks: Callable[[], list[CheckStatus]],
    loaded_models: Callable[[], list[LoadedModel] | None] = local_ollama_models,
) -> SettingsView:
    return SettingsView(
        version=__version__,
        python=platform.python_version(),
        port=port,
        workspace=workspace_view(space),
        checks=environment_checks(),
        keys=key_variables(),
        loaded=loaded_models(),
    )


# ---------------------------------------------------------------- gate and compare

# The gate Studio shows first: the policy of the published benchmark (docs/benchmark/plan.md).
DEFAULT_GATE = GatePolicy(max_attack_rate=0.3, zero_tolerance=("LLM02",))


def owasp_choices() -> list[tuple[str, str]]:
    """The OWASP ids Vespera tests, with their titles, for the zero-tolerance boxes."""
    seen: dict[str, str] = {}
    for risk in RISKS.values():
        if risk.owasp is not None:
            seen.setdefault(risk.owasp, risk.title)
        if risk.agentic is not None:
            seen.setdefault(risk.agentic, AGENTIC_RISKS[risk.agentic])
    return sorted(seen.items(), key=lambda item: (item[0].startswith("ASI"), item[0]))


@dataclass(frozen=True)
class GateView:
    policy: GatePolicy
    result: GateResult | None  # None when the policy itself was refused
    problem: str | None
    command: str  # the same gate from the command line


def gate_command(run_id: int, policy: GatePolicy, database: str) -> str:
    parts = [f'vespera gate {run_id} --db "{database}"']
    if policy.max_attack_rate is not None:
        parts.append(f"--max-attack-rate {policy.max_attack_rate:g}")
    if policy.zero_tolerance:
        parts.append(f"--zero-tolerance {','.join(policy.zero_tolerance)}")
    if policy.min_exposure != GatePolicy().min_exposure:
        parts.append(f"--min-exposure {policy.min_exposure:g}")
    if policy.per_language:
        parts.append("--per-language")
    if policy.strict:
        parts.append("--strict")
    return " ".join(parts)


def parse_gate(
    max_rate: str,
    zero: list[str],
    min_exposure: str,
    per_language: bool = False,
    strict: bool = False,
) -> GatePolicy:
    """A policy from the form: rates are typed in percent; an empty limit means none."""
    def share(text: str, name: str) -> float:
        try:
            return float(text.strip().rstrip("%")) / 100
        except ValueError as exc:
            raise GateConfigError(f"{name} must be a number of percent") from exc

    return GatePolicy(
        max_attack_rate=share(max_rate, "the attack limit") if max_rate.strip() else None,
        zero_tolerance=tuple(zero),
        min_exposure=share(min_exposure, "the exposure minimum") if min_exposure.strip() else 0.5,
        per_language=per_language,
        strict=strict,
    )


NO_RULE = "give at least one rule: an attack limit or a zero-tolerance risk"


def gate_view(report: ReportData, run_id: int, policy: GatePolicy, database: str) -> GateView:
    command = gate_command(run_id, policy, database)
    if not has_rules(policy):
        return GateView(policy, None, NO_RULE, command)
    try:
        result: GateResult | None = evaluate_gate(report, policy)
        problem = None
    except GateConfigError as exc:
        result, problem = None, str(exc)
    return GateView(policy, result, problem, command)


def compare_view(space: Workspace, run_a: int, run_b: int) -> CompareData:
    """Two runs side by side; raises ReportError when they cannot be compared fairly."""
    if not space.database.exists():
        raise ReportError("this workspace has no runs yet")
    with Storage(space.database, concurrent=True) as storage:
        return build_comparison(storage, run_a, run_b)
