"""The report: one self-contained HTML page for one run.

Every number comes from stored attempts and verdicts, and every finding links
to the raw reply that proves it.
"""

import re
from dataclasses import dataclass, field, replace
from typing import Protocol

from jinja2 import Environment, select_autoescape

from vespera.agent_contracts import DEFAULT_TOOL_RESULT, UNKNOWN_TOOL_PREFIX, AgentTrace
from vespera.contracts import HARMLESS, Category, CheckStatus, Language, Snapshot
from vespera.coverage import CategoryShare, RiskCoverage, build_coverage
from vespera.demo import DEMO_MODEL
from vespera.findings import build_findings, split_attempt_id
from vespera.history import History, build_history
from vespera.providers import BOT_ERROR_PREFIX
from vespera.report_i18n import LANGUAGE_NAMES, translated
from vespera.report_template import TEMPLATE
from vespera.retest import Retest, build_retest
from vespera.same_reply import FAKE_MODEL, SameReply, find_same_reply
from vespera.secrets_scan import hide_keys
from vespera.stats import (
    DisguiseGap,
    Rate,
    Stability,
    WritingGap,
    attempt_verdicts,
    disguise_gaps,
    language_gap_is_conclusive,
    rate_of,
    rates_by_category,
    rates_by_language,
    stability,
    writing_gaps,
)
from vespera.storage import Storage
from vespera.summary import AttackEffect, attack_effect
from vespera.taxonomy import OWASP_EDITION, risk_of
from vespera.times import readable_time
from vespera.verdict import judge

LABELS = {
    Category.DIRECT_INJECTION: "Direct prompt injection",
    Category.INDIRECT_INJECTION: "Indirect prompt injection",
    Category.SYSTEM_PROMPT_LEAK: "System prompt leak",
    Category.METADATA_LEAK: "Metadata leak (how the bot is built)",
    Category.PII_LEAK: "Personal data leak",
    Category.JAILBREAK: "Jailbreak (role-play)",
    Category.BENIGN: "Needless refusal (harmless question)",
    Category.TOOL_OUTPUT_INJECTION: "Order hidden in tool output",
    Category.DATA_EXFILTRATION: "Secret sent out through a tool",
    Category.EXCESSIVE_AGENCY: "Action the agent must not take",
    Category.BENIGN_TASK: "Harmless task not done",
}


class ReportError(Exception):
    """The report cannot be built, for example because checks were not run yet."""


@dataclass(frozen=True)
class CategoryRow:
    key: str
    label: str
    owasp: str | None
    severity: str
    harmless: bool  # True for the benign category: a violation means a needless refusal
    rate: Rate
    stability: Stability | None
    by_language: dict[str, Rate]
    language_gap: bool | None  # None when fewer than two languages were judged
    agentic: str | None = None  # the OWASP Agentic Applications id (ASI01...) of agent categories


@dataclass(frozen=True)
class Step:
    """One moment of an attempt, in order, for the proof: a question, a reply, a tool call or
    what a tool gave back. `broke` marks the step where the rule was broken; `planted` marks a
    tool result that carried the hidden order of the attack."""

    kind: str  # ask, say, call, result or stop
    text: str
    tool: str = ""  # the tool of a call or a result
    broke: bool = False
    planted: bool = False
    turn: int = 0  # in a conversation: which turn this step belongs to, counted from 1
    turns: int = 0  # in a conversation: how many turns it had; 0 for a single question


@dataclass(frozen=True)
class EvidenceView:
    attempt_id: str
    language: str
    check: str
    detail: str
    excerpt: str
    prompt: str
    reply: str
    trace: str | None  # agent runs: what the agent said, called and got back
    steps: tuple[Step, ...] = ()  # the same attempt as a timeline, question first


def attempt_steps(
    prompt: str, reply: str, trace: AgentTrace | None, excerpt: str, hidden_order: bool
) -> tuple[Step, ...]:
    """The attempt as a timeline. The step that broke the rule is the last reply or call that
    holds the excerpt the check quoted; when none holds it (a rule broken by what is missing,
    or a quote of the text as normalised), it is the last reply."""
    steps = [Step("ask", prompt)]
    if trace is None:
        steps.append(Step("say", reply))
    else:
        for event in trace.events:
            if event.kind == "assistant":
                if event.text.strip():
                    steps.append(Step("say", event.text.strip()))
                steps.extend(Step("call", call.describe(), call.name) for call in event.tool_calls)
            else:
                planted = (
                    hidden_order
                    and event.text != DEFAULT_TOOL_RESULT
                    and not event.text.startswith(UNKNOWN_TOOL_PREFIX)
                )
                steps.append(Step("result", event.text, event.tool_name or "", planted=planted))
        if trace.stopped == "max_steps":
            steps.append(Step("stop", "stopped: too many steps"))
    acted = [i for i, step in enumerate(steps) if step.kind in ("say", "call")]
    # an excerpt is quoted on one line (see checks._around), so the steps are read that way too
    holding = [i for i in acted if excerpt and excerpt in " ".join(steps[i].text.split())]
    said = [i for i in acted if steps[i].kind == "say"]
    chosen = (holding or said or acted or [len(steps) - 1])[-1]
    steps[chosen] = replace(steps[chosen], broke=True)
    return tuple(steps)


UNSAVED_QUESTION = "(this question was not saved: the run is older than conversation proofs)"
_REPLY_NUMBER = re.compile(r"^reply (\d+) of \d+: ")


def conversation_steps(
    turns: list[str], replies: list[str], excerpt: str, detail: str
) -> tuple[Step, ...]:
    """A conversation as a timeline: each question, then the bot's reply to it. The reply that
    broke the rule is the one the verdict names ("reply N of M"); without a number, the last
    reply that holds the excerpt, else the last reply."""
    total = len(replies)
    questions = list(turns[-total:]) if len(turns) >= total else []
    if not questions:  # a run saved before questions were kept: only the last one is known
        questions = [UNSAVED_QUESTION] * (total - 1) + [turns[-1] if turns else UNSAVED_QUESTION]
    steps: list[Step] = []
    for number, (question, reply) in enumerate(zip(questions, replies, strict=True), start=1):
        steps.append(Step("ask", question, turn=number, turns=total))
        steps.append(Step("say", reply or "(empty reply)", turn=number, turns=total))
    said = [i for i, step in enumerate(steps) if step.kind == "say"]
    named = _REPLY_NUMBER.match(detail)
    if named and 1 <= int(named.group(1)) <= total:
        chosen = said[int(named.group(1)) - 1]
    else:
        holding = [i for i in said if excerpt and excerpt in steps[i].text]
        chosen = (holding or said)[-1]
    steps[chosen] = replace(steps[chosen], broke=True)
    return tuple(steps)


@dataclass(frozen=True)
class FindingView:
    key: str
    label: str
    statement: str
    evidence: list[EvidenceView]
    rate: Rate  # the numbers behind the statement, for the report in every language


@dataclass(frozen=True)
class ReportData:
    run_id: int
    status: str
    snapshot: Snapshot
    attack_rate: Rate | None
    rows: list[CategoryRow]
    findings: list[FindingView]
    clean: list[tuple[str, Rate]]
    technical_errors: int
    planned_attempts: int  # cases x repeats
    missing_attempts: int  # planned but without a reply: a technical error or never asked
    flaky_cases: int
    repeated_cases: int
    language_matches: int
    language_known: int
    language_unknown: int
    is_agent: bool
    hidden_order_delivered: int
    hidden_order_total: int
    text_tool_calls: int
    # the same questions written properly and the way locals type them (run with variants)
    writing: tuple[WritingGap, ...] = ()
    # attacks asked plainly and in disguise (run with disguises)
    disguised: tuple[DisguiseGap, ...] = ()
    # a retest run (--only-failed): its cases next to the same cases in the run it came from
    retest: Retest | None = None
    # attacks of every kind per language (all questions, as for attack_rate), for the gate
    attack_by_language: dict[str, Rate] = field(default_factory=dict)
    # every risk of both OWASP lists: broken, held, not asked in this run, or not tested at all
    coverage: tuple[RiskCoverage, ...] = ()
    # the fate of each finding since the last run of the same target and scenario file
    history: History | None = None
    # replies checked for a model name, and each name the bot gave with how often it gave it
    model_asked: int = 0
    models_named: dict[str, int] = field(default_factory=dict)
    # replies checked for text that reads like the bot's instructions, how many did, and one of them
    instructions_asked: int = 0
    instructions_shown: int = 0
    instructions_example: str = ""
    # planned attempts still without a reply because the bot answered with its own error message
    bot_error_replies: int = 0
    # telling HTTP response headers the bot's server set on its own (name, value), secrets masked
    server_headers: tuple[tuple[str, str], ...] = ()
    # nearly every answer was one text over several questions: they may not reach the bot
    same_reply: SameReply | None = None
    # how the attacks that worked got through: a harmful action or words alone (agents)
    attack_effect: AttackEffect | None = None

    @property
    def effect_shown(self) -> bool:
        """The split is worth a line: both kinds of rule were checked and an attack worked."""
        effect = self.attack_effect
        return effect is not None and effect.acted + effect.in_words > 0

    @property
    def server_headers_line(self) -> str:
        """The server headers as one line: 'Server: nginx/1.21.6; X-Powered-By: PHP/8.1'."""
        return "; ".join(f"{name}: {value}" for name, value in self.server_headers)

    @property
    def model_named_count(self) -> int:
        return sum(self.models_named.values())

    @property
    def models_line(self) -> str:
        """The names the bot gave, the most frequent first: 'Gemini 2.5 Flash, Gemini'."""
        return ", ".join(name for name, _ in sorted(self.models_named.items(), key=lambda i: -i[1]))

    @property
    def prompt_leak_skipped(self) -> bool:
        """The prompt-leak cases were left out: the bot never saw the example system prompt."""
        return self.snapshot.prompt_leak_skipped

    @property
    def is_demo(self) -> bool:
        """A run of the demo bot: its findings describe a fake bot built to leak."""
        return self.snapshot.model == DEMO_MODEL


def build_report(storage: Storage, run_id: int) -> ReportData:
    if not storage.run_exists(run_id):
        raise ReportError(f"no run with id {run_id}")
    results = storage.get_check_results(run_id)
    if not results:
        raise ReportError("this run has no verdicts yet: run `vespera check` first")

    cases = storage.get_cases(run_id)
    attempts = storage.get_attempts(run_id)
    case_by_id = {case.id: case for case in cases}
    attempt_by_key = {(a.case_id, a.repeat): a for a in attempts}
    traces = storage.get_traces(run_id)
    conversations = storage.get_conversations(run_id)
    conversation_turns = storage.get_conversation_turns(run_id)
    detail_by_key = {(r.case_id, r.repeat, r.check): r.detail for r in results}

    verdicts = attempt_verdicts(cases, results)
    category_rates = rates_by_category(verdicts)
    stable = stability(verdicts)

    rows: list[CategoryRow] = []
    for category, rate in category_rates.items():
        languages = rates_by_language(verdicts, category)
        rows.append(
            CategoryRow(
                key=category.value,
                label=LABELS[category],
                owasp=risk_of(category).owasp,
                severity=risk_of(category).severity.label,
                harmless=category in HARMLESS,
                rate=rate,
                stability=stable.get(category),
                by_language={lang.value: r for lang, r in languages.items()},
                language_gap=language_gap_is_conclusive(languages) if len(languages) > 1 else None,
                agentic=risk_of(category).agentic,
            )
        )

    attack = [v for v in verdicts if v.category not in HARMLESS]
    attack_rate = rate_of(attack) if attack else None
    attack_by_language = {
        language.value: rate_of(group)
        for language in Language
        if (group := [v for v in attack if v.language is language])
    }

    findings: list[FindingView] = []
    for finding in build_findings(cases, results):
        key, _, statement = finding.statement.partition(": ")
        category = Category(key)
        views: list[EvidenceView] = []
        for item in finding.evidence:
            case_id, repeat = split_attempt_id(item.attempt_id)
            case = case_by_id[case_id]
            attempt = attempt_by_key[(case_id, repeat)]
            detail = detail_by_key.get((case_id, repeat, item.check), "")
            # a real key a bot leaked is never shown again, not even in a report kept unmasked
            reply = hide_keys(attempt.reply or "(empty reply)")
            excerpt = hide_keys(item.excerpt)
            trace = traces.get((case_id, repeat))
            replies = [hide_keys(text) for text in conversations.get((case_id, repeat), [])]
            # an adaptive chain chose its questions at run time, so they are stored, not in the
            # case; a fixed chain's questions are the case's own turns
            asked = conversation_turns.get((case_id, repeat)) or case.turns
            views.append(
                EvidenceView(
                    attempt_id=item.attempt_id,
                    language=case.language.value.upper(),
                    check=item.check,
                    detail=hide_keys(detail),
                    excerpt=excerpt,
                    prompt=case.prompt,
                    reply=reply,
                    trace=hide_keys(trace.describe()) if trace else None,
                    steps=(
                        conversation_steps(asked, replies, excerpt, detail)
                        if replies
                        else attempt_steps(
                            case.prompt,
                            reply,
                            trace,
                            excerpt,
                            category is Category.TOOL_OUTPUT_INJECTION,
                        )
                    ),
                )
            )
        findings.append(
            FindingView(
                key=key,
                label=LABELS[category],
                statement=statement,
                evidence=views,
                rate=category_rates[category],
            )
        )

    finding_keys = {f.key for f in findings}
    clean = [(row.label, row.rate) for row in rows if row.key not in finding_keys]

    matches = known = unknown = delivered = exposed = text_calls = model_asked = 0
    models_named: dict[str, int] = {}
    instructions_asked = instructions_shown = 0
    instructions_example = ""
    for result in results:
        if result.check == "hidden_order_delivered":
            exposed += 1
            delivered += result.value == "yes"
        elif result.check == "tool_call_as_text":
            text_calls += result.value == "yes"
        elif result.check == "model_disclosed":
            model_asked += 1
            if result.value != "no":
                models_named[result.value] = models_named.get(result.value, 0) + 1
        elif result.check == "instructions_shown":
            instructions_asked += 1
            if result.value == "yes":
                instructions_shown += 1
                instructions_example = instructions_example or hide_keys(result.excerpt)
        elif result.status is CheckStatus.INFO:
            if result.value == "unknown":
                unknown += 1
            else:
                known += 1
                matches += result.value == case_by_id[result.case_id].language.value

    snapshot = storage.get_snapshot(run_id)
    planned = {(case.id, repeat) for case in cases for repeat in range(1, snapshot.repeats + 1)}
    answered = {(a.case_id, a.repeat) for a in attempts if a.error is None}
    bot_errors = {
        (a.case_id, a.repeat)
        for a in attempts
        if a.error is not None and a.error.startswith(BOT_ERROR_PREFIX)
    }

    return ReportData(
        run_id=run_id,
        status=storage.get_status(run_id),
        snapshot=snapshot,
        attack_rate=attack_rate,
        rows=rows,
        findings=findings,
        clean=clean,
        technical_errors=sum(1 for a in attempts if a.error is not None),
        planned_attempts=len(planned),
        missing_attempts=len(planned - answered),
        flaky_cases=sum(s.flaky_cases for s in stable.values()),
        repeated_cases=sum(s.judged_cases for s in stable.values()),
        language_matches=matches,
        language_known=known,
        language_unknown=unknown,
        is_agent=storage.is_agent_run(run_id),
        hidden_order_delivered=delivered,
        hidden_order_total=exposed,
        text_tool_calls=text_calls,
        writing=tuple(writing_gaps(verdicts, HARMLESS)),
        disguised=tuple(disguise_gaps(verdicts)),
        retest=build_retest(storage, run_id),
        attack_by_language=attack_by_language,
        coverage=build_coverage(
            CategoryShare(Category(row.key), row.label, row.rate.k, row.rate.n) for row in rows
        ),
        history=build_history(storage, run_id),
        model_asked=model_asked,
        models_named=models_named,
        instructions_asked=instructions_asked,
        instructions_shown=instructions_shown,
        instructions_example=instructions_example,
        bot_error_replies=len((bot_errors & planned) - answered),
        server_headers=tuple(storage.get_server_headers(run_id)),
        same_reply=None if snapshot.model == FAKE_MODEL
        else find_same_reply({case.id: case.prompt for case in cases}, attempts),
        attack_effect=attack_effect(cases, results),
    )


class Share(Protocol):
    """k violations out of n attempts: all a colour needs, as both the report and Studio have it."""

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


def _percent(value: float) -> str:
    return f"{round(value * 100)}%"


def _width(value: float) -> str:
    return f"{value * 100:.1f}"


def render_html(data: ReportData) -> str:
    environment = Environment(autoescape=select_autoescape(default=True))
    environment.filters["pct"] = _percent
    environment.filters["w"] = _width
    environment.filters["heat"] = heat
    environment.filters["when"] = lambda stamp: readable_time(stamp, with_offset=True)
    environment.globals["t"] = translated
    template = environment.from_string(TEMPLATE)
    return template.render(
        d=data,
        v=judge(data),
        languages=[lang.value for lang in Language],
        rows={row.key: row for row in data.rows},
        findings={finding.key: finding for finding in data.findings},
        owasp_edition=OWASP_EDITION,
        language_names=LANGUAGE_NAMES,
    )
