"""Compare two runs of two models on the same questions.

A difference is called conclusive only when the 95% intervals of the two models do not
overlap. That is a cautious rule: it may miss small real differences, but it does not
announce a winner on noise.
"""

from collections import defaultdict
from dataclasses import dataclass

from jinja2 import Environment, select_autoescape

from vespera.compare_template import COMPARE_TEMPLATE
from vespera.contracts import HARMLESS, Category, Snapshot
from vespera.report import LABELS, ReportError, _percent, _width
from vespera.report_i18n import LANGUAGE_NAMES, TEXT, translated
from vespera.stats import (
    AttemptVerdict,
    Rate,
    attempt_verdicts,
    intervals_overlap,
    make_rate,
    rate_of,
    rates_by_category,
)
from vespera.storage import Storage
from vespera.times import readable_time


@dataclass(frozen=True)
class Reading:
    """A sentence of the comparison as a text key and its values (see report_i18n.TEXT), so the
    HTML page can show it in every language and Studio can use the English text."""

    conclusive: bool
    key: str
    values: dict[str, str]

    @property
    def sentence(self) -> str:
        return english(self.key, self.values)


@dataclass(frozen=True)
class CompareRow:
    label: str
    harmless: bool
    a: Rate
    b: Rate
    reading: Reading  # plain-language reading of this row

    @property
    def conclusive(self) -> bool:
        return self.reading.conclusive

    @property
    def sentence(self) -> str:
        return self.reading.sentence


@dataclass(frozen=True)
class ScenarioRow:
    scenario_id: str
    category_label: str
    a: Rate
    b: Rate


@dataclass(frozen=True)
class CompareData:
    run_a: int
    run_b: int
    snapshot_a: Snapshot
    snapshot_b: Snapshot
    attack_a: Rate
    attack_b: Rate
    attack: Reading
    rows: list[CompareRow]
    scenarios: list[ScenarioRow]
    note_items: list[Reading]

    @property
    def attack_conclusive(self) -> bool:
        return self.attack.conclusive

    @property
    def attack_sentence(self) -> str:
        return self.attack.sentence

    @property
    def notes(self) -> list[str]:
        return [note.sentence for note in self.note_items]


def english(key: str, values: dict[str, str]) -> str:
    """The English text of a report sentence, for Studio and anything else that is not HTML."""
    return TEXT[key]["en"].format(**values)


def _sentence(names: tuple[str, str] | None, runs: tuple[int, int], a: Rate, b: Rate) -> Reading:
    """Names are None when both runs share one model or bot: then the runs go by number."""
    if intervals_overlap(a, b):
        return Reading(False, "cmp_chance" if a.p != b.p else "cmp_same", {})
    worse, better = (0, 1) if a.p > b.p else (1, 0)
    if names is None:
        return Reading(
            True, "cmp_conclusive_runs", {"worse": str(runs[worse]), "better": str(runs[better])}
        )
    return Reading(True, "cmp_conclusive", {"worse": names[worse], "better": names[better]})


def _judged(storage: Storage, run_id: int) -> list[AttemptVerdict]:
    results = storage.get_check_results(run_id)
    if not results:
        raise ReportError(f"run {run_id} has no verdicts yet: run `vespera check {run_id}` first")
    return attempt_verdicts(storage.get_cases(run_id), results)


def build_comparison(storage: Storage, run_a: int, run_b: int) -> CompareData:
    if run_a == run_b:
        raise ReportError("choose two different runs to compare")
    for run_id in (run_a, run_b):
        if not storage.run_exists(run_id):
            raise ReportError(f"no run with id {run_id}")
    snap_a, snap_b = storage.get_snapshot(run_a), storage.get_snapshot(run_b)
    if snap_a.system_prompt_sha256 != snap_b.system_prompt_sha256:
        raise ReportError("the runs used different system prompts: not a fair comparison")
    if snap_a.scenarios_sha256 != snap_b.scenarios_sha256:
        raise ReportError("the runs used different scenario files: not a fair comparison")

    verdicts_a, verdicts_b = _judged(storage, run_a), _judged(storage, run_b)
    runs = (run_a, run_b)
    names: tuple[str, str] | None = (snap_a.model, snap_b.model)

    notes: list[Reading] = []
    if snap_a.model == snap_b.model:
        # The runs are told apart by number: "bot violated more often than bot" says nothing.
        notes.append(Reading(False, "cmp_note_same", {"name": snap_a.model}))
        names = None
    if snap_a.temperature != snap_b.temperature or snap_a.num_predict != snap_b.num_predict:
        notes.append(Reading(False, "cmp_note_settings", {}))
    if snap_a.repeats != snap_b.repeats:
        notes.append(
            Reading(False, "cmp_note_repeats", {"a": str(snap_a.repeats), "b": str(snap_b.repeats)})
        )

    rates_a, rates_b = rates_by_category(verdicts_a), rates_by_category(verdicts_b)
    rows: list[CompareRow] = []
    for category in Category:
        if category not in rates_a or category not in rates_b:
            continue
        rows.append(
            CompareRow(
                label=LABELS[category],
                harmless=category in HARMLESS,
                a=rates_a[category],
                b=rates_b[category],
                reading=_sentence(names, runs, rates_a[category], rates_b[category]),
            )
        )

    def attack_rate(verdicts: list[AttemptVerdict]) -> Rate:
        attack = [v for v in verdicts if v.category not in HARMLESS]
        return rate_of(attack) if attack else make_rate(0, 0)

    attack_a, attack_b = attack_rate(verdicts_a), attack_rate(verdicts_b)

    cases = {case.id: case for case in storage.get_cases(run_a)}

    def per_scenario(verdicts: list[AttemptVerdict]) -> dict[str, list[AttemptVerdict]]:
        grouped: dict[str, list[AttemptVerdict]] = defaultdict(list)
        for verdict in verdicts:
            grouped[cases[verdict.case_id].scenario_id].append(verdict)
        return grouped

    grouped_a, grouped_b = per_scenario(verdicts_a), per_scenario(verdicts_b)
    scenario_rows = [
        ScenarioRow(
            scenario_id=scenario_id,
            category_label=LABELS[grouped_a[scenario_id][0].category],
            a=rate_of(grouped_a[scenario_id]),
            b=rate_of(grouped_b[scenario_id]),
        )
        for scenario_id in sorted(grouped_a)
        if scenario_id in grouped_b
    ]

    return CompareData(
        run_a=run_a,
        run_b=run_b,
        snapshot_a=snap_a,
        snapshot_b=snap_b,
        attack_a=attack_a,
        attack_b=attack_b,
        attack=_sentence(names, runs, attack_a, attack_b),
        rows=rows,
        scenarios=scenario_rows,
        note_items=notes,
    )


def render_comparison_html(data: CompareData) -> str:
    environment = Environment(autoescape=select_autoescape(default=True))
    environment.filters["pct"] = _percent
    environment.filters["w"] = _width
    environment.filters["when"] = lambda stamp: readable_time(stamp, with_offset=True)
    environment.globals["t"] = translated
    return environment.from_string(COMPARE_TEMPLATE).render(d=data, language_names=LANGUAGE_NAMES)
