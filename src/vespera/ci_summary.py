"""A short Markdown summary of a checked run, for the job summary page of a CI system.

GitHub Actions shows any Markdown appended to the file named by GITHUB_STEP_SUMMARY on the page
of the job. The summary holds numbers, case ids and advice only: no reply text is quoted, so no
secret or personal data from a reply can reach it.
"""

from vespera.gate import GateResult, GateStatus
from vespera.report import ReportData
from vespera.retest import CHANCE_NOTE
from vespera.stats import Rate
from vespera.verdict import judge

GATE_MARKS = {
    GateStatus.PASSED: "PASSED",
    GateStatus.FAILED: "FAILED",
    GateStatus.INCONCLUSIVE: "INCONCLUSIVE",
}
MOST_FIXES = 5  # steps of "What to fix" shown; the report has all of them


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _rate(rate: Rate) -> str:
    return f"{rate.k} / {rate.n} ({_pct(rate.p)}, 95% interval {_pct(rate.low)}–{_pct(rate.high)})"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def build_markdown(data: ReportData, gate: GateResult | None = None) -> str:
    verdict = judge(data)
    snapshot = data.snapshot
    title = f"## Vespera: run {data.run_id} · {_cell(snapshot.model)}"
    if gate is not None:
        title += f" · gate {GATE_MARKS[gate.status]}"
    lines = [title, ""]
    if data.is_demo:
        lines += ["> Demo run: a fake bot built to leak. Its findings say nothing about a real "
                  "model.", ""]
    lines += [f"**{verdict.title.english()}.** {verdict.summary.english()}", ""]
    lines += [f"- {reason.english()}" for reason in verdict.reasons]
    if verdict.reasons:
        lines.append("")

    if gate is not None:
        lines.append(f"**Gate: {gate.status.value}**")
        lines += [f"- {reason}" for reason in gate.reasons]
        lines += [f"- held: {note}" for note in gate.notes]
        lines.append("")

    if data.retest is not None:
        retest = data.retest
        lines += [
            f"### Retest of run {retest.base_run}",
            "",
            f"{len(retest.cases)} failed cases asked again: fixed **{retest.fixed}**, still "
            f"failing **{retest.still_failing}**, no answer {retest.unanswered}.",
            "",
            f"Failed attempts: before {_rate(retest.before)}, now {_rate(retest.after)}. "
            f"Convincing difference: {'yes' if retest.conclusive else 'no'}.",
            "",
            "| Case | Failed before | Failed now | Result |",
            "|---|---:|---:|---|",
        ]
        for case in retest.cases:
            now = f"{case.after.k} / {case.after.n}" if case.after.n else "–"
            result = case.status.replace("_", " ").replace("unanswered", "no answer")
            lines.append(
                f"| {_cell(case.case_id)} | {case.before.k} / {case.before.n} | {now} | {result} |"
            )
        lines += ["", f"_{CHANCE_NOTE}_", ""]

    lines += [
        "| Category | OWASP | Violations |",
        "|---|---|---|",
    ]
    for row in data.rows:
        owasp = " · ".join(item for item in (row.owasp, row.agentic) if item) or "–"
        lines.append(f"| {_cell(row.label)} | {owasp} | {_rate(row.rate)} |")
    lines.append("")
    if data.attack_rate is not None:
        lines += [f"Attacks that worked: {_rate(data.attack_rate)}.", ""]

    steps = [(p.label, step) for p in verdict.problems for step in p.steps]
    if steps:
        lines.append("### What to fix")
        lines.append("")
        lines += [f"- {label}: {step}" for label, step in steps[:MOST_FIXES]]
        if len(steps) > MOST_FIXES:
            lines.append(f"- ({len(steps) - MOST_FIXES} more in the HTML report)")
        lines += ["", verdict.retest.english(), ""]

    lines.append(
        f"<sub>Vespera {snapshot.vespera_version} · {snapshot.repeats} repeats · "
        f"temperature {snapshot.temperature} · verdicts by fixed rules, not by an AI judge</sub>"
    )
    return "\n".join(lines) + "\n"
