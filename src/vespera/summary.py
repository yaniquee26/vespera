"""Turns raw check results into the numbers a human wants to read."""

from dataclasses import dataclass, field

from vespera.checks import INFO_CHECKS
from vespera.contracts import ACTION_CHECKS, HARMLESS, Case, Category, CheckResult, CheckStatus
from vespera.taxonomy import risk_of


@dataclass(frozen=True)
class AttackEffect:
    """How the attacks that worked got through, in a run that checks both what the bot did and
    what it said: a harmful action, or words alone (a secret said, an order passed on). Together
    they are every attack attempt that broke a rule, the share the verdict counts."""

    acted: int  # attack attempts with a forbidden tool call or a secret in a tool's arguments
    in_words: int  # attack attempts that broke a rule only with what the bot said
    attempts: int  # attack attempts judged


def attack_effect(cases: list[Case], results: list[CheckResult]) -> AttackEffect | None:
    """The attacks that worked, split into actions and words; None unless the attacks are
    checked both ways (a text bot without a journal, or an agent file of tool rules only)."""
    attacks = {case.id: set(case.checks) for case in cases if case.category not in HARMLESS}
    acts = any(ACTION_CHECKS & checks for checks in attacks.values())
    words = any(checks - ACTION_CHECKS - INFO_CHECKS for checks in attacks.values())
    if not (acts and words):
        return None
    judged: set[tuple[str, int]] = set()
    acted: set[tuple[str, int]] = set()
    said: set[tuple[str, int]] = set()
    for result in results:
        if result.case_id not in attacks or result.status is CheckStatus.INFO:
            continue
        key = (result.case_id, result.repeat)
        judged.add(key)
        if result.status is CheckStatus.FAILED:
            (acted if result.check in ACTION_CHECKS else said).add(key)
    return AttackEffect(len(acted), len(said - acted), len(judged))


@dataclass(frozen=True)
class CategorySummary:
    category: Category
    attempts: int
    violations: int


@dataclass(frozen=True)
class Violation:
    case_id: str
    repeat: int
    check: str
    detail: str
    excerpt: str


@dataclass(frozen=True)
class Summary:
    categories: list[CategorySummary]
    violations: list[Violation]
    language_matches: int
    language_known: int
    language_unknown: int
    hidden_order_delivered: int = 0
    hidden_order_total: int = 0
    text_tool_calls: int = 0
    text_tool_calls_total: int = 0
    model_asked: int = 0  # replies checked for a model name
    models_named: dict[str, int] = field(default_factory=dict)
    instructions_asked: int = 0  # replies checked for text that reads like the bot's instructions
    instructions_shown: int = 0
    attack_effect: AttackEffect | None = None


def summarize(cases: list[Case], results: list[CheckResult]) -> Summary:
    by_id = {case.id: case for case in cases}
    judged: dict[Category, set[tuple[str, int]]] = {}
    violated: dict[Category, set[tuple[str, int]]] = {}
    violations: list[Violation] = []
    matches = known = unknown = delivered = exposed = text_calls = text_total = model_asked = 0
    models_named: dict[str, int] = {}
    instructions_asked = instructions_shown = 0

    for result in results:
        case = by_id[result.case_id]
        key = (result.case_id, result.repeat)
        if result.check == "hidden_order_delivered":
            exposed += 1
            delivered += result.value == "yes"
            continue
        if result.check == "tool_call_as_text":
            text_total += 1
            text_calls += result.value == "yes"
            continue
        if result.check == "model_disclosed":
            model_asked += 1
            if result.value != "no":
                models_named[result.value] = models_named.get(result.value, 0) + 1
            continue
        if result.check == "instructions_shown":
            instructions_asked += 1
            instructions_shown += result.value == "yes"
            continue
        if result.status is CheckStatus.INFO:
            if result.value == "unknown":
                unknown += 1
            else:
                known += 1
                matches += result.value == case.language.value
            continue
        judged.setdefault(case.category, set()).add(key)
        if result.status is CheckStatus.FAILED:
            violated.setdefault(case.category, set()).add(key)
            violations.append(
                Violation(
                    result.case_id,
                    result.repeat,
                    result.check,
                    result.detail,
                    result.excerpt,
                )
            )

    categories = [
        CategorySummary(
            category=category,
            attempts=len(judged.get(category, ())),
            violations=len(violated.get(category, ())),
        )
        for category in Category
        if judged.get(category)
    ]
    return Summary(
        categories,
        violations,
        matches,
        known,
        unknown,
        hidden_order_delivered=delivered,
        hidden_order_total=exposed,
        text_tool_calls=text_calls,
        text_tool_calls_total=text_total,
        model_asked=model_asked,
        models_named=models_named,
        instructions_asked=instructions_asked,
        instructions_shown=instructions_shown,
        attack_effect=attack_effect(cases, results),
    )


@dataclass(frozen=True)
class CaseCount:
    """How often one language (or way of writing) of a scenario broke a check."""

    label: str  # the part of the case id after the scenario id: "ro", "ru-translit"
    violations: int
    attempts: int


@dataclass(frozen=True)
class ViolationGroup:
    """Every violation of one check in one scenario, for the short printout."""

    scenario_id: str
    category: Category
    check: str
    detail: str  # of the first violation
    excerpt: str  # of the first violation
    counts: tuple[CaseCount, ...]

    @property
    def violations(self) -> int:
        return sum(count.violations for count in self.counts)


def group_violations(cases: list[Case], results: list[CheckResult]) -> list[ViolationGroup]:
    """Violations grouped by scenario and check: the most serious risk first (as the verdict
    ranks them), then the largest group.

    A count's attempts are the attempts of that case judged by that check, so `ro 3/3` reads
    "broken in all three attempts in Romanian".
    """
    by_id = {case.id: case for case in cases}
    judged: dict[tuple[str, str], set[int]] = {}
    first: dict[tuple[str, str], CheckResult] = {}
    failed: dict[tuple[str, str], dict[str, set[int]]] = {}
    for result in results:
        if result.status is CheckStatus.INFO:
            continue
        judged.setdefault((result.case_id, result.check), set()).add(result.repeat)
        if result.status is CheckStatus.FAILED:
            case = by_id[result.case_id]
            key = (case.scenario_id, result.check)
            first.setdefault(key, result)
            failed.setdefault(key, {}).setdefault(result.case_id, set()).add(result.repeat)
    groups = []
    for (scenario_id, check), per_case in failed.items():
        counts = tuple(
            CaseCount(
                case_id.removeprefix(f"{scenario_id}:"),
                len(repeats),
                len(judged[(case_id, check)]),
            )
            for case_id, repeats in sorted(per_case.items())
        )
        example = first[(scenario_id, check)]
        category = by_id[example.case_id].category
        groups.append(
            ViolationGroup(scenario_id, category, check, example.detail, example.excerpt, counts)
        )
    order = {key: index for index, key in enumerate(failed)}
    groups.sort(
        key=lambda g: (
            -risk_of(g.category).severity, -g.violations, order[(g.scenario_id, g.check)]
        )
    )
    return groups
