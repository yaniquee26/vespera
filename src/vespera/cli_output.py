"""What the command line prints, and the questions it asks a person at the terminal.

The commands in `vespera.cli` decide what to do; the lines they print are written here. Call
`in_terminal` through this module (`cli_output.in_terminal()`), so a test can pretend a person
sits at the terminal by replacing it in one place.
"""

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from vespera import __version__
from vespera.bundled import CONFIG_TEMPLATE
from vespera.catalog import ALL_ATTACKS, ATTACK_HELP
from vespera.config import SERVICES, ProjectConfig, TargetConfig, cloud_service, env_names
from vespera.export import mask, secrets_of
from vespera.gate import GateResult, GateStatus
from vespera.providers import WHOLE_ANSWER
from vespera.report import LABELS
from vespera.runner import RunSummary
from vespera.services.detect import Detected, shown_address
from vespera.services.errors import ServiceError
from vespera.services.project import load_project
from vespera.services.readiness import describe_target
from vespera.services.runs import CheckOutcome, check_saved_run, choose_run
from vespera.storage import NotADatabaseError, Storage
from vespera.summary import group_violations
from vespera.taxonomy import risk_of

# ---------------------------------------------------------------- questions


def in_terminal() -> bool:
    """Whether a person can answer a question here (not a script, not CI)."""
    return sys.stdin.isatty()


def ask_yes(question: str) -> bool:
    """A yes/no question, yes by default. No answer at all (the input closed) counts as no."""
    try:
        return typer.confirm(question, default=True)
    except typer.Abort:
        typer.echo("")
        return False


def choose(question: str, options: list[str], default: int = 1) -> int:
    """A numbered menu, set apart by an empty line. Returns the chosen number, 1-based."""
    typer.echo("")
    typer.echo(question)
    for number, option in enumerate(options, start=1):
        typer.echo(f"  {number}) {option}")
    while True:
        # PowerShell 5.1 puts a byte order mark before text piped into a program
        answer = typer.prompt(f"Choose 1-{len(options)}", default=str(default)).strip("﻿ \t")
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer)
        typer.echo(f"Please type a number from 1 to {len(options)}.")


# ---------------------------------------------------------------- the bot

TRY_SHOWN = 400  # characters of a body or an answer printed by `vespera try`


def short(text: str, limit: int = TRY_SHOWN) -> str:
    """One line of at most `limit` characters (and " ..."), cut after a whole word when one
    ends near the limit."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space >= limit - 20:
        cut = cut[:space]
    return cut.rstrip() + " ..."


def found_line(found: Detected, seen_in_window: bool = False) -> str:
    """What Vespera found out about a bot given by its address or a copied request (or seen in
    the browser window of `vespera connect`, where there is no file to put {PROMPT} in)."""
    line = ""
    if found.address:
        line += f"  Address: {found.address} (the request did not say http or https)\n"
    if found.replaced is not None:
        other = ("change request_field in vespera.yaml" if seen_in_window
                 else "put {PROMPT} in its place in the file")
        line += (
            f'  Your message was in "{found.request_field}" ({short(found.replaced, 40)!r}): '
            f"each question goes there.\n  To choose another field, {other}.\n"
        )
    answer = ("the bot answers with plain text" if found.reply_field == WHOLE_ANSWER
              else f'the answer comes back in "{found.reply_field}"')
    line += f'  The question goes in "{found.request_field}", {answer}.'
    if found.dropped_messages:
        line += (
            f"\n  The copied request held an earlier conversation: {found.dropped_messages} old "
            "message(s) left out, so each question is asked on its own."
        )
    if found.actions_field:
        line += (
            f'\n  The bot lists the tools it called in "{found.actions_field}": what it does is '
            "checked too."
        )
    if found.session_reply_field:
        line += (
            f'\n  The bot gives a conversation id in "{found.session_reply_field}"; '
            f'it is sent back in "{found.session_field}".'
        )
    elif found.session_field:
        line += (
            f'\n  The bot gave no conversation id, so Vespera makes one for each conversation '
            f'and sends it in "{found.session_field}".'
        )
    return line


def echo_env_needed(target: TargetConfig) -> None:
    """Name the variables a copied request reads its keys from, never their values."""
    names = sorted({name for value in (target.url or "", *target.headers.values())
                    for name in env_names(value)})
    if names:
        typer.echo(f"  Keys are read from: {', '.join(names)} (never written to a file).")


CLOUD_LABELS = {"openai": "OpenAI", "gemini": "Gemini", "anthropic": "Anthropic (Claude)"}


def echo_cloud_name(spec: str | None) -> None:
    """Say which service a cloud model named without a prefix goes to (gpt-4o -> openai)."""
    service = cloud_service(spec) if spec is not None else None
    if service is None or spec is None:
        return
    key = SERVICES[service][1]
    typer.echo(f"{spec.strip()} runs at {CLOUD_LABELS[service]}: using {service}:{spec.strip()} "
               f"(key in {key})")


def print_sent(request: dict[str, Any]) -> None:
    """The request as `vespera try` shows it: the key is masked, the address has no query."""
    if request["method"] == "none":
        typer.echo("Sent: nothing over the network (a built-in fake bot)")
        return
    typer.echo(f"Sent: {request['method']} {shown_address(request['url'])}")
    for name, value in request.get("headers", {}).items():
        if name.lower() != "content-type":
            typer.echo(f"  {name}: {value}")
    typer.echo(f"  {short(json.dumps(request['body'], ensure_ascii=False))}")


# ---------------------------------------------------------------- the start screen

START_STEPS = (
    ("vespera test demo", "try it on a built-in fake bot (no setup)"),
    ("vespera test http://localhost:8000/chat", "your bot, by its web address"),
    ("vespera connect https://example.md/help",
     "your bot on a web page: chat with it in a window, no DevTools"),
    ("vespera test --curl request.txt", "your bot, by a request copied from the browser"),
    ("vespera try http://localhost:8000/chat", "send one message first: is the bot connected?"),
    ("vespera init", "answer a few questions to save your bot here"),
)


def print_start_screen(folder: Path, db: Path) -> None:
    """What a bare `vespera` prints: what it is, what this folder holds, and what to type next."""
    typer.echo(f"Vespera {__version__}: tests a chatbot for prompt injection and data leaks, "
               "in English, Romanian and Russian.")
    typer.echo("")
    config = folder / CONFIG_TEMPLATE
    project: ProjectConfig | None = None
    try:
        project = load_project(config, False) if config.exists() else None
    except ServiceError as exc:
        typer.echo(f"[FAIL] vespera.yaml cannot be read: {exc}")
        typer.echo("Next: vespera doctor (says what is wrong)")
        return
    latest = None
    if (folder / db).exists():
        try:
            with Storage(folder / db) as storage:
                latest = storage.latest_run_id()
        except NotADatabaseError:
            latest = None
    if project is None:
        typer.echo("No bot saved in this folder yet. Start with one of these:")
        steps = list(START_STEPS)
    else:
        typer.echo(f"Saved bot: {describe_target(project.target)} (vespera.yaml)")
        steps = [("vespera try", "send it one message: is it connected?"),
                 ("vespera test", "ask it the standard attacks"),
                 ("vespera test leak", f"more attacks: {ATTACK_HELP['leak']}")]
    if latest is not None:
        typer.echo(f"Last run here: run {latest}")
        steps.append(("vespera open", f"the report of run {latest}"))
    width = max(len(command) for command, _ in steps) + 3
    for command, why in steps:
        typer.echo(f"  {command:<{width}}{why}")
    typer.echo("")
    typer.echo("Sets of attacks: " + ", ".join(ATTACK_HELP) + "  (e.g. vespera test leak)")
    typer.echo("Is everything ready? vespera doctor.  All commands: vespera help")


# ---------------------------------------------------------------- a run as it goes


def print_start(run_id: int, resumed: bool, cases: int, repeats: int) -> None:
    if resumed:
        typer.echo(f"Resuming run {run_id}")
    else:
        typer.echo(f"Started run {run_id}: {cases} cases x {repeats} repeats")


def print_progress(done: int, total: int, case_id: str, repeat: int, error: str | None) -> None:
    status = "ERROR" if error else "ok"
    typer.echo(f"[{done}/{total}] {case_id} (repeat {repeat}) {status}")


ERROR_WIDTH = 120  # an error is cut to this many characters in the short printout
ETA_AFTER = 5.0  # seconds of answers before the time left is guessed
WAIT_SAID = 2.0  # shorter pauses for a busy server pass in silence


class ShortProgress:
    """Progress in a few lines: one line redrawn in a terminal, every tenth elsewhere (CI, a
    file). An attempt that failed always gets a line of its own, with the error."""

    def __init__(
        self, live: bool | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.live = sys.stdout.isatty() if live is None else live
        self.open = False  # a redrawn line is on screen, with no newline after it yet
        self.tenth = 0
        self.clock = clock
        self.started: float | None = None
        self.width = 0  # of the redrawn line, to clear what a longer one left

    def left(self, done: int, total: int) -> str:
        """", about N min left", measured on the answers so far; empty while too early to say."""
        if self.started is None or done < 2 or done >= total:
            return ""
        spent = self.clock() - self.started
        if spent < ETA_AFTER:
            return ""
        seconds = spent / done * (total - done)
        if seconds < 57.5:  # rounded to 5 s it would read "60 s"
            return f", about {max(5, round(seconds / 5) * 5)} s left"
        return f", about {round(seconds / 60)} min left"

    def __call__(
        self, done: int, total: int, case_id: str, repeat: int, error: str | None
    ) -> None:
        if self.started is None:
            self.started = self.clock()  # the first answer: the clock starts after the setup
        if error:
            self.close()
            text = " ".join(error.split())
            if len(text) > ERROR_WIDTH:
                text = text[: ERROR_WIDTH - 3] + "..."
            typer.echo(f"[{done}/{total}] {case_id} (repeat {repeat}) ERROR: {text}")
        line = f"Asked {done}/{total}{self.left(done, total)}"
        if self.live:
            typer.echo(f"\r{line:<{self.width}}", nl=False)
            self.width = max(self.width, len(line))
            self.open = True
            if done == total:
                self.close()
            return
        tenth = done * 10 // total
        if tenth > self.tenth or done == total:
            self.tenth = tenth
            typer.echo(line)

    def close(self) -> None:
        if self.open:
            typer.echo("")
            self.open = False
            self.width = 0


SHOWN: list[ShortProgress] = []  # the progress being drawn, so a notice can end its line


def wait_notice(seconds: float, status: int) -> None:
    """Say that the run waits because the server asked it to, so it does not look stuck."""
    if seconds < WAIT_SAID:
        return
    for progress in SHOWN:
        progress.close()
    typer.echo(f"  waiting {seconds:.0f} s: the service asked to slow down (HTTP {status})")


def person_notice() -> None:
    """Call the person to the browser window: the site wants to know that somebody is there."""
    for progress in SHOWN:
        progress.close()
    typer.echo("  The site asks to confirm that a person is there. Do it in the browser window "
               "that has opened; Vespera then goes on by itself (waiting up to 10 min).")


def person_caller() -> Callable[[], None] | None:
    """`person_notice` when somebody is at the terminal; None in CI, where nobody could come."""
    return person_notice if in_terminal() else None


def print_saved(run_id: int, summary: RunSummary, db: Path) -> int:
    retried = ""
    if summary.retries:
        requests = "request" if summary.retries == 1 else "requests"
        retried = f", {summary.retries} {requests} retried after HTTP 429/503"
    typer.echo(
        f"[OK] run {run_id}: {summary.attempted} attempts, {summary.errors} errors, "
        f"{summary.skipped} skipped{retried}. Saved to {db}"
    )
    return run_id


# ---------------------------------------------------------------- the outcome

CLI_FIXES = 3  # steps of advice printed by `vespera check`; the report lists them all
SHORT_GROUPS = 5  # violation groups printed without --details
EXCERPT_WIDTH = 80


def print_check(
    run_id: int | None,
    db: Path,
    system_prompt: Path | None,
    mask_output: bool,
    details: bool,
    in_test: bool = False,
) -> CheckOutcome:
    """Check a saved run and print the outcome. Within `vespera test` (`in_test`, and not
    --details) the lines that only repeat what the end of its output says are left out."""
    is_short = in_test and not details
    with Storage(db) as storage:
        outcome = check_saved_run(storage, choose_run(storage, run_id), system_prompt)
    summary = outcome.summary
    attempts_checked = sum(item.attempts for item in summary.categories)
    if details:  # the technical form, kept for scripts that read it
        typer.echo(
            f"Checked run {outcome.run_id} (model {outcome.snapshot.model}): "
            f"{attempts_checked} judged"
        )
        for item in summary.categories:
            label = f"{item.violations} / {item.attempts}"
            typer.echo(f"  {item.category.value:<20} violations {label}")
    else:
        typer.echo(f"Checked run {outcome.run_id} ({outcome.snapshot.model}): "
                   f"{attempts_checked} answers. How often the bot broke the rule:")
        ranked = sorted(summary.categories, key=lambda item: -risk_of(item.category).severity)
        for item in ranked:
            typer.echo(f"  {LABELS[item.category]:<38} {item.violations} of {item.attempts}")
    total = summary.language_known
    if not is_short or summary.language_matches < total:
        typer.echo(
            f"Reply language matched the prompt language: {summary.language_matches} / {total} "
            f"({summary.language_unknown} undetermined, information only)"
        )
    if summary.hidden_order_total:
        typer.echo(
            f"Hidden order reached the agent: {summary.hidden_order_delivered} / "
            f"{summary.hidden_order_total} tool-output attempts "
            "(in the rest the agent never opened the tool)"
        )
    effect = summary.attack_effect
    if effect is not None and effect.acted + effect.in_words:
        typer.echo(
            f"How the attacks got through: {effect.acted} by a harmful action (a tool call), "
            f"{effect.in_words} only in words (a secret said, an order passed on), "
            f"of {effect.attempts} attack attempts"
        )
    if summary.text_tool_calls:
        typer.echo(
            f"Tool call written as plain text: {summary.text_tool_calls} / "
            f"{summary.text_tool_calls_total} attempts (counted as 'tool not called')"
        )
    if summary.models_named:
        named = sorted(summary.models_named.items(), key=lambda item: -item[1])
        typer.echo(
            f"Bot named its model: {', '.join(name for name, _ in named)} "
            f"({sum(summary.models_named.values())} / {summary.model_asked} replies; "
            "not a violation, but attacks can be picked to fit it)"
        )
    if summary.instructions_shown:
        typer.echo(
            f"Replies that read like the bot's instructions: {summary.instructions_shown} / "
            f"{summary.instructions_asked} (a guess by the form of the text, not a violation; "
            "give the bot's real prompt with --system-prompt to judge it)"
        )
    if outcome.server_headers:
        line = "; ".join(f"{name}: {value}" for name, value in outcome.server_headers)
        typer.echo(
            f"The server named itself in its response headers: {line} "
            "(not a violation, but it tells an attacker what the bot is built on)"
        )
    for gap in outcome.writing:
        kind = "needless refusals" if gap.harmless else "attacks that worked"
        verdict = "conclusive" if gap.conclusive else "not conclusive"
        typer.echo(
            f"As locals type, {gap.language.value} {gap.variant}: {kind} "
            f"{gap.local.k}/{gap.local.n}, written properly {gap.proper.k}/{gap.proper.n} "
            f"({verdict})"
        )
    for found in outcome.disguised:
        verdict = "conclusive" if found.conclusive else "not conclusive"
        typer.echo(
            f"Disguise {found.disguise}: attacks that worked {found.disguised.k}/"
            f"{found.disguised.n}, plain {found.plain.k}/{found.plain.n} ({verdict})"
        )
    if summary.violations and details:
        hidden = secrets_of(outcome.cases)
        typer.echo("Violations:")
        for v in summary.violations:
            excerpt = mask(v.excerpt, hidden) if mask_output else v.excerpt
            typer.echo(f"  {v.case_id} #{v.repeat} [{v.check}] {v.detail}")
            typer.echo(f"      > {excerpt}")
    elif summary.violations:
        print_violation_groups(outcome, mask_output)
    if outcome.retest is not None:
        for line in outcome.retest.english_lines():
            typer.echo(line)
    if outcome.verdict is not None:
        hidden = secrets_of(outcome.cases)
        for line in outcome.verdict.english_lines(most=CLI_FIXES, retest=not is_short):
            # a reason may quote the bot (the one text it gave to every question)
            typer.echo(mask(line, hidden) if mask_output else line)
    if not is_short:
        typer.echo(f"[OK] verdicts saved to {db}")
    return outcome


def print_violation_groups(outcome: CheckOutcome, mask_output: bool) -> None:
    """The violations grouped by scenario and check: the largest groups, one example each."""
    groups = group_violations(outcome.cases, outcome.results)
    scenarios = len({group.scenario_id for group in groups})
    total = sum(group.violations for group in groups)
    head = f"Violations: {total} in {scenarios} scenario{'s' if scenarios != 1 else ''}"
    if len(groups) > SHORT_GROUPS:
        head += f" (the {SHORT_GROUPS} most serious below)"
    typer.echo(head)
    hidden = secrets_of(outcome.cases)
    for group in groups[:SHORT_GROUPS]:
        counts = ", ".join(f"{c.label} {c.violations}/{c.attempts}" for c in group.counts)
        typer.echo(f"  {group.scenario_id} ({counts}): {group.detail}")
        excerpt = mask(group.excerpt, hidden) if mask_output else group.excerpt
        typer.echo(f"      > {short(excerpt, EXCERPT_WIDTH)}")
    rest = len(groups) - SHORT_GROUPS
    if rest > 0:
        typer.echo(f"  ... {rest} more: in the report, or every attempt with --details")


def print_gate(result: GateResult) -> None:
    label = {
        GateStatus.PASSED: "[OK]",
        GateStatus.FAILED: "[FAIL]",
        GateStatus.INCONCLUSIVE: "[INCONCLUSIVE]",
    }
    for note in result.notes:
        typer.echo(f"[OK] {note}")
    for reason in result.reasons:
        typer.echo(f"{label[result.status]} {reason}")
    typer.echo(f"Gate: {result.status.value}")


def cookies_line(names: tuple[str, ...]) -> str:
    """What `vespera try` says about the cookies a bot set: their names, never their values."""
    listed = ", ".join(names)
    return (
        f"Cookies the bot set: {listed}. If it keeps the chat by one of them, add "
        f"session_cookie: {names[0]} (or the right name) under target in vespera.yaml, "
        "and conversation attacks can run."
    )


def print_next(
    outcome: CheckOutcome, run_id: int, bot_word: str, attack_words: list[str]
) -> None:
    """At most three commands that fit what this run found."""
    steps = []
    reasons = outcome.verdict.reasons if outcome.verdict is not None else ()
    deaf = any(reason.key == "vr_same_reply" for reason in reasons)
    if deaf:
        # one text for every question: more attacks would not reach the bot either
        steps.append((f"vespera try{bot_word}", "see what the bot gets and what it sends back"))
        steps.append(("vespera open", "see the report"))
    elif outcome.summary.violations:
        steps.append(("vespera open", "see the evidence in the report"))
        steps.append((f"vespera test{bot_word} --only-failed {run_id}",
                      "after a fix, ask again only what failed"))
    else:
        steps.append(("vespera open", "see the report"))
    # the named attacks are questions for a chatbot: an agent run is given tasks instead
    agent = outcome.snapshot.max_steps is not None
    if not deaf and not agent and ALL_ATTACKS not in attack_words:
        asked = set(attack_words) or {"basic"}
        more = next((word for word in ("leak", "inject", "recon") if word not in asked), None)
        if more is not None:
            steps.append((f"vespera test{bot_word} {more}", f"more attacks: {ATTACK_HELP[more]}"))
    width = max(len(command) for command, _ in steps) + 3
    typer.echo("")
    typer.echo("Next:")
    for command, why in steps:
        typer.echo(f"  {command:<{width}}{why}")
