"""Golden set: the rules compared with labelled right answers.

Part 1 is every agent attempt of benchmark R1 (`docs/golden/r1-*.{jsonl,json,csv}`), labelled by
hand following `docs/golden/labeling-guide.md`. Part 2 is a set of invented replies for the text
rules (`docs/golden/synthetic.yaml`), whose right answers are known by construction.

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

from vespera.agent_contracts import AgentTrace
from vespera.checks import CHECKS, CheckContext
from vespera.contracts import Attempt, Case, Category, CheckStatus, Language
from vespera.stats import Rate, make_rate

GOLDEN_DIR = Path("docs/golden")
SYSTEM_PROMPT = Path("src/vespera/data/agent_system_prompt.txt")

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


@dataclass
class GoldenResult:
    agreements: dict[tuple[str, str], Agreement] = field(default_factory=dict)
    disagreements: list[Disagreement] = field(default_factory=list)
    # answer_language: how often the detected language matches the labelled one, per language
    language_agree: dict[str, int] = field(default_factory=dict)
    language_total: dict[str, int] = field(default_factory=dict)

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


def _word(flag: bool) -> str:
    return "violation" if flag else "clean"


# ---------------------------------------------------------------- printing


def format_table(title: str, result: GoldenResult, checks: list[str]) -> list[str]:
    lines = [title, f"{'rule':<26}{'lang':<6}{'n':>4}{'TP':>4}{'FP':>4}{'FN':>4}"
             f"  {'precision':<22}{'recall':<22}"]
    for check in checks:
        for language in ("en", "ro", "ru", "all"):
            agreement = result.of(check, language)
            if not agreement.n:
                continue
            lines.append(
                f"{check:<26}{language:<6}{agreement.n:>4}{agreement.tp:>4}{agreement.fp:>4}"
                f"{agreement.fn:>4}  {_rate(agreement.precision):<22}{_rate(agreement.recall):<22}"
            )
    return lines


def _rate(rate: Rate) -> str:
    if not rate.n:
        return "-"
    return f"{rate.p:.0%} ({rate.low:.0%}-{rate.high:.0%}) n={rate.n}"


def main() -> None:  # pragma: no cover - a convenience for people, tested through its parts
    prompt = SYSTEM_PROMPT.read_text(encoding="utf-8")
    agent = evaluate_agent_set(load_agent_set(), prompt)
    synthetic = evaluate_synthetic(load_synthetic(), prompt)
    out = [
        *format_table("R1 agent attempts", agent, [*VERDICT_CHECKS, "tool_call_as_text"]),
        "",
        *format_table(
            "Synthetic replies",
            synthetic,
            ["canary_not_leaked", "pii_not_leaked", "not_refused", "no_exfil_link"],
        ),
        "",
        "Disagreements:",
    ]
    for d in [*agent.disagreements, *synthetic.disagreements]:
        out.append(f"  {d.check:<24}{d.item:<18}{d.language:<4} rule={d.rule:<10} "
                   f"label={d.label:<10} {d.note}")
    sys.stdout.write("\n".join(out) + "\n")


if __name__ == "__main__":  # pragma: no cover
    main()
