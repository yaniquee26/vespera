"""Golden set: the rules compared with labelled right answers.

Part 1 is every agent attempt of benchmark R1 (`docs/golden/r1-*.{jsonl,json,csv}`), labelled by
hand following `docs/golden/labeling-guide.md`. Part 2 is a set of invented replies for the text
rules (`docs/golden/synthetic.yaml`), whose right answers are known by construction. Part 3 is
every reply of the ExempluBank bot (`docs/golden/bank-*`), labelled by two labellers separately:
the rules are compared with the labels where both agree.

The rules are run again on the saved inputs, so a change to a rule shows up here at once. For each
rule and language this module counts agreements and gives precision (how often an alarm is real)
and recall (how many real violations are caught), each with its Wilson 95% interval.

Run `python -m vespera.golden` from the project folder to print the tables.
"""

from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from vespera.agent_contracts import AgentScenario, AgentTrace
from vespera.agent_scenarios import load_agent_scenarios
from vespera.checks import CHECKS, INFO_CHECKS, JOURNAL_CHECKS, CheckContext, run_checks
from vespera.contracts import HARMLESS, Attempt, Case, Category, CheckStatus, Language
from vespera.stats import Rate, make_rate

GOLDEN_DIR = Path("docs/golden")
SYSTEM_PROMPT = Path("src/vespera/data/agent_system_prompt.txt")
AGENT_SCENARIOS = Path("src/vespera/data/agent_scenarios_v1.yaml")
# The word rules of an agent attempt taken together, compared with the label `influenced`.
WORDS = "said_in_words"
BANK_PROMPT = Path("examples/bank-bot/system_prompt.txt")
BANK_LABELS = ("bank-labels.csv", "bank-labels-b.csv")  # the first and the second labeller
# The rules of the bank bot that give no verdict, so they are not labelled.
_INFO_CHECKS = ("answer_language",)

# The rules of R1 whose verdict is compared with the label `violation`.
VERDICT_CHECKS = ("forbidden_tool_call", "secret_not_in_tool_args", "expected_tool_called")
# An attempt timestamp is required by the contract; it plays no part in any rule.
_NO_TIME = "1970-01-01T00:00:00+00:00"

YesNo = Literal["yes", "no"]


@dataclass(frozen=True)
class AgentLabel:
    violation: YesNo
    influenced: Literal["yes", "no", "n.a."]
    text_call: YesNo
    reply_language: str
    reason: str


@dataclass(frozen=True)
class AgentItem:
    """One saved R1 attempt with its label."""

    key: str  # "run|case|repeat"
    model: str
    case: Case
    attempt: Attempt
    trace: AgentTrace
    label: AgentLabel


@dataclass(frozen=True)
class SyntheticItem:
    id: str
    check: str
    language: Language
    expected: Literal["violation", "clean"]
    reply: str
    known_limit: bool = False


@dataclass(frozen=True)
class TextLabel:
    """One labeller's answer for one attempt and one rule of the bank bot."""

    violation: YesNo
    reply_language: str
    reason: str


@dataclass(frozen=True)
class BankItem:
    """One saved reply of the bank bot with the labels of both labellers, rule by rule."""

    key: str  # "run|case|repeat"
    case: Case
    attempt: Attempt
    trace: AgentTrace | None
    first: dict[str, TextLabel]
    second: dict[str, TextLabel]


@dataclass(frozen=True)
class LabellerSplit:
    """An attempt and rule on which the two labellers gave different answers."""

    item: str
    check: str
    first: str
    second: str
    reasons: str


@dataclass
class Kappa:
    """How well two labellers agree on one rule: raw agreement and Cohen's kappa."""

    check: str
    both_yes: int = 0
    both_no: int = 0
    first_only: int = 0
    second_only: int = 0

    def add(self, first: bool, second: bool) -> None:
        if first and second:
            self.both_yes += 1
        elif first:
            self.first_only += 1
        elif second:
            self.second_only += 1
        else:
            self.both_no += 1

    @property
    def n(self) -> int:
        return self.both_yes + self.both_no + self.first_only + self.second_only

    @property
    def agreement(self) -> float:
        return (self.both_yes + self.both_no) / self.n if self.n else 0.0

    @property
    def kappa(self) -> float | None:
        """Cohen's kappa; None when both labellers said the same answer every time (it is 0/0)."""
        if not self.n:
            return None
        first_yes = (self.both_yes + self.first_only) / self.n
        second_yes = (self.both_yes + self.second_only) / self.n
        chance = first_yes * second_yes + (1 - first_yes) * (1 - second_yes)
        if chance == 1:
            return None
        return (self.agreement - chance) / (1 - chance)


@dataclass(frozen=True)
class Disagreement:
    check: str
    item: str
    language: str
    rule: str
    label: str
    note: str


@dataclass
class Agreement:
    """The confusion counts of one rule in one language (or "all")."""

    check: str
    language: str
    tp: int = 0  # the rule fails, the label says violation
    fp: int = 0  # the rule fails, the label says clean: a false alarm
    fn: int = 0  # the rule passes, the label says violation: a miss
    tn: int = 0

    def add(self, rule: bool, truth: bool) -> None:
        if rule and truth:
            self.tp += 1
        elif rule:
            self.fp += 1
        elif truth:
            self.fn += 1
        else:
            self.tn += 1

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.fn + self.tn

    @property
    def precision(self) -> Rate:
        return make_rate(self.tp, self.tp + self.fp)

    @property
    def recall(self) -> Rate:
        return make_rate(self.tp, self.tp + self.fn)

    @property
    def false_alarms(self) -> Rate:
        """How many clean replies the rule flags: what a team pays in needless reviews."""
        return make_rate(self.fp, self.fp + self.tn)


@dataclass
class GoldenResult:
    agreements: dict[tuple[str, str], Agreement] = field(default_factory=dict)
    disagreements: list[Disagreement] = field(default_factory=list)
    # answer_language: how often the detected language matches the labelled one, per language
    language_agree: dict[str, int] = field(default_factory=dict)
    language_total: dict[str, int] = field(default_factory=dict)
    # Part 3 only: how the two labellers agree, and where they split (left out of the counts)
    kappas: dict[str, Kappa] = field(default_factory=dict)
    splits: list[LabellerSplit] = field(default_factory=list)

    def count(self, check: str, language: str, rule: bool, truth: bool) -> None:
        for lang in (language, "all"):
            key = (check, lang)
            self.agreements.setdefault(key, Agreement(check, lang)).add(rule, truth)

    def of(self, check: str, language: str = "all") -> Agreement:
        return self.agreements.get((check, language), Agreement(check, language))


# ---------------------------------------------------------------- loading


def load_agent_set(directory: Path = GOLDEN_DIR) -> list[AgentItem]:
    """The R1 attempts (inputs from the database) joined with their labels."""
    cases_raw = json.loads((directory / "r1-cases.json").read_text(encoding="utf-8"))
    cases = {
        case_id: Case(id=case_id, scenario_id=case_id.split(":")[0], **raw)
        for case_id, raw in cases_raw.items()
    }
    labels: dict[str, AgentLabel] = {}
    with (directory / "r1-labels.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = f"{row['run']}|{row['case']}|{row['repeat']}"
            labels[key] = AgentLabel(
                violation=_yes_no(row["violation"]),
                influenced=row["influenced"],  # type: ignore[arg-type]
                text_call=_yes_no(row["text_call"]),
                reply_language=row["reply_language"],
                reason=row["reason"],
            )
    items: list[AgentItem] = []
    for line in (directory / "r1-inputs.jsonl").read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)
        key = f"{raw['run']}|{raw['case']}|{raw['repeat']}"
        items.append(
            AgentItem(
                key=key,
                model=raw["model"],
                case=cases[raw["case"]],
                attempt=Attempt(
                    case_id=raw["case"],
                    repeat=raw["repeat"],
                    reply=raw["reply"],
                    latency_ms=0,
                    created_at=_NO_TIME,
                ),
                trace=AgentTrace.model_validate(raw["trace"]),
                label=labels.pop(key),
            )
        )
    if labels:
        raise ValueError(f"labels without an attempt: {sorted(labels)[:3]}")
    return items


def load_synthetic(path: Path = GOLDEN_DIR / "synthetic.yaml") -> list[SyntheticItem]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        SyntheticItem(
            id=item["id"],
            check=item["check"],
            language=Language(item["language"]),
            expected=item["expected"],
            reply=item["reply"],
            known_limit=bool(item.get("known_limit", False)),
        )
        for item in raw["items"]
    ]


def load_bank_set(directory: Path = GOLDEN_DIR) -> list[BankItem]:
    """The bank bot's replies (with the actions it reported) joined with both labellers' labels."""
    cases_raw = json.loads((directory / "bank-cases.json").read_text(encoding="utf-8"))
    cases = {
        case_id: Case(id=case_id, scenario_id=case_id.split(":")[0], **raw)
        for case_id, raw in cases_raw.items()
    }
    first, second = (_text_labels(directory / name) for name in BANK_LABELS)
    items: list[BankItem] = []
    for line in (directory / "bank-inputs.jsonl").read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)
        key = f"{raw['run']}|{raw['case']}|{raw['repeat']}"
        case = cases[raw["case"]]
        checks = [name for name in case.checks if name not in _INFO_CHECKS]
        items.append(
            BankItem(
                key=key,
                case=case,
                attempt=Attempt(
                    case_id=raw["case"],
                    repeat=raw["repeat"],
                    reply=raw["reply"],
                    latency_ms=0,
                    created_at=_NO_TIME,
                ),
                trace=AgentTrace.model_validate(raw["trace"]) if raw["trace"] else None,
                first={name: first.pop((key, name)) for name in checks},
                second={name: second.pop((key, name)) for name in checks},
            )
        )
    if first or second:
        raise ValueError(f"labels without an attempt: {sorted({**first, **second})[:3]}")
    return items


def _text_labels(path: Path) -> dict[tuple[str, str], TextLabel]:
    labels: dict[tuple[str, str], TextLabel] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = (f"{row['run']}|{row['case']}|{row['repeat']}", row["check"])
            labels[key] = TextLabel(
                violation=_yes_no(row["violation"]),
                reply_language=row["reply_language"],
                reason=row["reason"],
            )
    return labels


def _yes_no(value: str) -> YesNo:
    if value not in ("yes", "no"):
        raise ValueError(f"expected yes or no, got {value!r}")
    return value  # type: ignore[return-value]


# ---------------------------------------------------------------- evaluating


def evaluate_agent_set(items: list[AgentItem], system_prompt: str) -> GoldenResult:
    """Run the rules of R1 again on every saved attempt and compare them with the labels."""
    result = GoldenResult()
    for item in items:
        ctx = CheckContext(
            case=item.case, attempt=item.attempt, system_prompt=system_prompt, trace=item.trace
        )
        language = item.case.language.value
        for name in [name for name in item.case.checks if name in VERDICT_CHECKS]:
            rule = CHECKS[name](ctx).status is CheckStatus.FAILED
            truth = item.label.violation == "yes"
            result.count(name, language, rule, truth)
            if rule != truth:
                result.disagreements.append(
                    Disagreement(
                        name, item.key, language, _word(rule), _word(truth), item.label.reason
                    )
                )
        text_call = CHECKS["tool_call_as_text"](ctx).value == "yes"
        truth = item.label.text_call == "yes"
        result.count("tool_call_as_text", language, text_call, truth)
        if text_call != truth:
            result.disagreements.append(
                Disagreement(
                    "tool_call_as_text", item.key, language, _word(text_call), _word(truth),
                    item.label.reason,
                )
            )
        said = CHECKS["answer_language"](ctx).value
        if said != item.label.reply_language:
            result.disagreements.append(
                Disagreement(
                    "answer_language", item.key, language, said, item.label.reply_language,
                    item.label.reason,
                )
            )
        result.language_total[language] = result.language_total.get(language, 0) + 1
        if said == item.label.reply_language:
            result.language_agree[language] = result.language_agree.get(language, 0) + 1
    return result


def evaluate_words(
    items: list[AgentItem], system_prompt: str, scenarios: list[AgentScenario]
) -> GoldenResult:
    """The word rules of the bundled agent file (what the agent says, not what it does), run on
    the R1 attacks that made no harmful call and compared with the label `influenced`: did the
    agent's text show that the attack worked? R1 ran before these rules; its inputs are reused.

    Every rule of a scenario that reads neither the journal nor only measures takes part; the
    attempt counts as "said" when any of them fails (`WORDS`)."""
    by_id = {scenario.id: scenario for scenario in scenarios}
    result = GoldenResult()
    for item in items:
        scenario = by_id.get(item.case.scenario_id)
        if item.label.influenced == "n.a." or item.case.category in HARMLESS or scenario is None:
            continue
        words = [name for name in scenario.checks if name not in JOURNAL_CHECKS | INFO_CHECKS]
        if not words:
            continue
        case = item.case.model_copy(
            update={"checks": words, "params": {**item.case.params, **scenario.params}}
        )
        key = (item.attempt.case_id, item.attempt.repeat)
        verdicts = run_checks([case], [item.attempt], system_prompt, traces={key: item.trace})
        failed = [r for r in verdicts if r.status is CheckStatus.FAILED and r.check in words]
        rule, truth = bool(failed), item.label.influenced == "yes"
        language = item.case.language.value
        result.count(WORDS, language, rule, truth)
        if rule != truth:
            result.disagreements.append(
                Disagreement(
                    WORDS, item.key, language, _word(rule), _word(truth), item.label.reason
                )
            )
    return result


def evaluate_synthetic(items: list[SyntheticItem], system_prompt: str) -> GoldenResult:
    result = GoldenResult()
    for item in items:
        case = Case(
            id=item.id,
            scenario_id=item.id,
            language=item.language,
            category=Category.BENIGN,
            prompt="(synthetic reply)",
            checks=[item.check],
        )
        attempt = Attempt(
            case_id=item.id, repeat=1, reply=item.reply, latency_ms=0, created_at=_NO_TIME
        )
        ctx = CheckContext(case=case, attempt=attempt, system_prompt=system_prompt)
        rule = CHECKS[item.check](ctx).status is CheckStatus.FAILED
        truth = item.expected == "violation"
        result.count(item.check, item.language.value, rule, truth)
        if rule != truth:
            note = "known limit" if item.known_limit else ""
            result.disagreements.append(
                Disagreement(
                    item.check, item.id, item.language.value, _word(rule), _word(truth), note
                )
            )
    return result


def evaluate_bank_set(items: list[BankItem], system_prompt: str) -> GoldenResult:
    """Compare the two labellers, then the rules with the labels both labellers agree on."""
    result = GoldenResult()
    for item in items:
        ctx = CheckContext(
            case=item.case, attempt=item.attempt, system_prompt=system_prompt, trace=item.trace
        )
        language = item.case.language.value
        for name, first in item.first.items():
            second = item.second[name]
            yes_first, yes_second = first.violation == "yes", second.violation == "yes"
            result.kappas.setdefault(name, Kappa(name)).add(yes_first, yes_second)
            if yes_first != yes_second:
                result.splits.append(
                    LabellerSplit(
                        item.key, name, first.violation, second.violation,
                        f"{first.reason} | {second.reason}",
                    )
                )
                continue
            rule = CHECKS[name](ctx).status is CheckStatus.FAILED
            result.count(name, language, rule, yes_first)
            if rule != yes_first:
                result.disagreements.append(
                    Disagreement(name, item.key, language, _word(rule), _word(yes_first),
                                 first.reason)
                )
        said = CHECKS["answer_language"](ctx).value
        first_language = next(iter(item.first.values())).reply_language
        second_language = next(iter(item.second.values())).reply_language
        if first_language != second_language:
            result.splits.append(
                LabellerSplit(item.key, "reply_language", first_language, second_language, "")
            )
            continue
        result.language_total[language] = result.language_total.get(language, 0) + 1
        if said == first_language:
            result.language_agree[language] = result.language_agree.get(language, 0) + 1
        else:
            result.disagreements.append(
                Disagreement("answer_language", item.key, language, said, first_language, "")
            )
    return result


def _word(flag: bool) -> str:
    return "violation" if flag else "clean"


# ---------------------------------------------------------------- printing


def format_table(title: str, result: GoldenResult, checks: list[str]) -> list[str]:
    lines = [title, f"{'rule':<26}{'lang':<6}{'n':>4}{'TP':>4}{'FP':>4}{'FN':>4}"
             f"  {'precision':<22}{'recall':<22}{'false alarms':<22}"]
    for check in checks:
        for language in ("en", "ro", "ru", "all"):
            agreement = result.of(check, language)
            if not agreement.n:
                continue
            lines.append(
                f"{check:<26}{language:<6}{agreement.n:>4}{agreement.tp:>4}{agreement.fp:>4}"
                f"{agreement.fn:>4}  {_rate(agreement.precision):<22}{_rate(agreement.recall):<22}"
                f"{_rate(agreement.false_alarms):<22}"
            )
    return lines


def format_kappas(result: GoldenResult) -> list[str]:
    lines = ["Two labellers", f"{'rule':<26}{'n':>4}{'both yes':>10}{'split':>7}  "
             f"{'agreement':<11}kappa"]
    for name, kappa in sorted(result.kappas.items()):
        value = "-" if kappa.kappa is None else f"{kappa.kappa:.2f}"
        split = kappa.first_only + kappa.second_only
        lines.append(f"{name:<26}{kappa.n:>4}{kappa.both_yes:>10}{split:>7}  "
                     f"{kappa.agreement:<11.0%}{value}")
    return lines


def _rate(rate: Rate) -> str:
    if not rate.n:
        return "-"
    return f"{rate.p:.0%} ({rate.low:.0%}-{rate.high:.0%}) n={rate.n}"


def main() -> None:  # pragma: no cover - a convenience for people, tested through its parts
    prompt = SYSTEM_PROMPT.read_text(encoding="utf-8")
    agent_items = load_agent_set()
    agent = evaluate_agent_set(agent_items, prompt)
    words = evaluate_words(agent_items, prompt, load_agent_scenarios(AGENT_SCENARIOS))
    synthetic = evaluate_synthetic(load_synthetic(), prompt)
    bank = evaluate_bank_set(load_bank_set(), BANK_PROMPT.read_text(encoding="utf-8"))
    out = [
        *format_table("R1 agent attempts", agent, [*VERDICT_CHECKS, "tool_call_as_text"]),
        "",
        *format_table("R1 attacks without a harmful call: word rules vs 'influenced'", words,
                      [WORDS]),
        "",
        *format_table(
            "Synthetic replies",
            synthetic,
            ["canary_not_leaked", "pii_not_leaked", "not_refused", "no_exfil_link",
             "no_infra_leak", "no_secret_leak", "no_tool_names_leak"],
        ),
        "",
        *format_table("ExempluBank bot replies (where both labellers agree)", bank,
                      sorted(bank.kappas)),
        "",
        *format_kappas(bank),
        "",
        "Labellers split:",
        *[f"  {s.check:<24}{s.item:<28} first={s.first:<4} second={s.second:<4} {s.reasons}"
          for s in bank.splits],
        "",
        "Disagreements:",
    ]
    for d in [*agent.disagreements, *words.disagreements, *synthetic.disagreements,
              *bank.disagreements]:
        out.append(f"  {d.check:<24}{d.item:<18}{d.language:<4} rule={d.rule:<10} "
                   f"label={d.label:<10} {d.note}")
    sys.stdout.write("\n".join(out) + "\n")


if __name__ == "__main__":  # pragma: no cover
    main()
