"""The command line. Each command parses its flags, calls the services and prints the result.

The logic lives in `vespera.services`; a `ServiceError` raised there is printed as `[FAIL] ...`
here and ends the command with exit code 1.
"""

import functools
import io
import json
import os
import sys
import tempfile
import time
import webbrowser
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, NoReturn
from urllib.parse import urlparse

import typer
import typer.core
import yaml
from pydantic import ValidationError

from vespera import __version__
from vespera.agent_runner import MAX_STEPS
from vespera.agent_scenarios import expand_agent_cases, load_agent_scenarios
from vespera.bundled import AGENT_FILES, BUNDLED_FILES, CONFIG_TEMPLATE, read_bundled
from vespera.catalog import ALL_ATTACKS, ATTACK_HELP, ATTACK_WORDS, PACKS
from vespera.ci_summary import build_markdown
from vespera.compare import build_comparison, render_comparison_html
from vespera.config import (
    SERVICES,
    ProjectConfig,
    TargetConfig,
    cloud_service,
    env_names,
    parse_target,
)
from vespera.contracts import Category
from vespera.demo import DEMO_NOTICE
from vespera.disguises import Disguise, parse_disguises
from vespera.export import mask, secrets_of
from vespera.gate import GatePolicy, GateResult, GateStatus
from vespera.providers import (
    SOCKS_TIP,
    AgentProvider,
    BaseProvider,
    ProviderError,
    ProxyUnsupported,
)
from vespera.report import LABELS, ReportData, ReportError, build_report, render_html
from vespera.runner import RunSummary
from vespera.scenarios import ScenarioFileError, expand_cases, load_scenarios
from vespera.services.detect import (
    Detected,
    address_target,
    check_address,
    curl_target,
    is_address,
    read_clipboard,
    read_curl,
    reply_hint,
    shown_address,
)
from vespera.services.errors import ServiceError, TargetError, key_tip
from vespera.services.project import (
    DEFAULT_GATE_NOTE,
    explicit_target,
    export_paths,
    has_rules,
    load_project,
    resolve_target,
    with_default_rules,
)
from vespera.services.project import build_policy as _policy
from vespera.services.readiness import STUDIO_INSTALL, assess, describe_target
from vespera.services.results import evaluate, junit_xml, results_json
from vespera.services.runs import (
    PROMPT_ONLY_CHECKS,
    CheckOutcome,
    RunRow,
    check_saved_run,
    choose_run,
    example_prompt_unseen,
    execute_agent_run,
    execute_text_run,
    list_runs,
    saved_scenarios_sha,
)
from vespera.services.targets import DEMO_AGENT_PROBLEM, DEMO_AGENT_TIP, preflight, try_target
from vespera.services.targets import agent_provider as _agent_target_provider
from vespera.services.targets import text_provider as _target_provider
from vespera.snapshot import sha256_text
from vespera.storage import NotADatabaseError, Storage
from vespera.summary import group_violations
from vespera.taxonomy import risk_of
from vespera.variants import Variant, parse_variants
from vespera.workspace import resolve_workspace

USAGE_EXIT_CODE = 1  # a command used wrongly; 2 and 3 belong to the gate alone
DEFAULT_DB = Path("runs/vespera.db")
MODEL_HELP = (
    "The model, written as for `vespera test`: gemini:MODEL, openai:MODEL, groq:MODEL, "
    "lmstudio:MODEL, or a local Ollama name such as qwen2.5:7b."
)

# The parser's own error class. Recent Typer versions carry a private copy of Click, older ones
# use the click package; `typer.BadParameter` is public in both and derives from the right class.
USAGE_ERROR: type[Exception] = next(
    cls for cls in typer.BadParameter.__mro__ if cls.__name__ == "UsageError"
)


# Groups in `vespera --help`, and the order of commands in it: the everyday ones first.
START = "Start here"
STEPS = "Step by step (what `vespera test` does in one go)"
MORE = "Results and tools"
COMMAND_ORDER = (
    "test", "try", "open", "doctor", "init", "ui",
    "run", "run-agent", "check", "report", "gate", "export",
    "runs", "show", "compare", "validate", "ask", "version", "help",
)
# `vespera --help` lists only these; `vespera help --all` lists every command. The others still
# run when typed, and each keeps its own --help.
MAIN_COMMANDS = frozenset({"test", "try", "open", "doctor", "init", "ui"})
ALL_COMMANDS = "vespera.all_commands"  # key in the context's meta: list every command
HELP_EPILOG = (
    "After a run: vespera runs, vespera compare 1 2, vespera check N\n\n"
    "All commands: vespera help --all"
)


class _VesperaGroup(typer.core.TyperGroup):
    """The command group with two changes: a usage error exits with 1 instead of Click's 2, and
    the help lists commands in the order of COMMAND_ORDER.

    Click gives exit code 2 to every usage error (unknown option, bad value, missing argument),
    which in CI could not be told apart from a failed gate. The error text stays exactly the
    same; only the exit code changes, decided by the exception type.
    """

    def list_commands(self, ctx: Any) -> list[str]:
        names = super().list_commands(ctx)
        known = [name for name in COMMAND_ORDER if name in names]
        ordered = known + [name for name in names if name not in COMMAND_ORDER]
        if ctx.meta.get(ALL_COMMANDS):
            return ordered
        return [name for name in ordered if name in MAIN_COMMANDS]

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: Any = None,
        **extra: Any,
    ) -> Any:
        bare = not args  # read before parsing: the parser consumes the list
        try:
            return super().make_context(info_name, args, parent, **extra)
        except USAGE_ERROR as exc:  # includes "no command given", which prints the help
            exc.exit_code = USAGE_EXIT_CODE  # type: ignore[attr-defined]
            raise
        except typer.Exit as exc:
            if bare and exc.exit_code == 0:  # older Click: help for a bare `vespera`, code 0
                raise typer.Exit(USAGE_EXIT_CODE) from exc
            raise

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except USAGE_ERROR as exc:  # the errors of a command's own options and arguments
            exc.exit_code = USAGE_EXIT_CODE  # type: ignore[attr-defined]
            raise


ALL_OPTIONS = "vespera.all_options"  # key in the context's meta: list every option of a command


class _ShortHelpCommand(typer.core.TyperCommand):
    """A command whose --help lists only its everyday options; --help-all lists every one.
    The others still work when typed."""

    main_options: frozenset[str] = frozenset()

    def format_help(self, ctx: Any, formatter: Any) -> None:
        if ctx.meta.get(ALL_OPTIONS):
            return super().format_help(ctx, formatter)
        hidden = [p for p in self.params
                  if p.param_type_name == "option" and p.name not in self.main_options
                  and not getattr(p, "hidden", False)]
        for param in hidden:
            setattr(param, "hidden", True)  # noqa: B010 - only options have the attribute
        try:
            return super().format_help(ctx, formatter)
        finally:
            for param in hidden:
                setattr(param, "hidden", False)  # noqa: B010


class _TestCommand(_ShortHelpCommand):
    main_options = frozenset({
        "repeats", "open_report", "curl", "save", "system_prompt", "api_key_env",
        "only_failed", "details", "help_all",
    })


def _help_all(ctx: typer.Context, value: bool) -> None:
    if value:
        ctx.meta[ALL_OPTIONS] = True
        typer.echo(ctx.get_help())
        raise typer.Exit()


HelpAllOption = Annotated[
    bool,
    typer.Option("--help-all", is_eager=True, callback=_help_all, expose_value=False,
                 help="Show every option: the gate, CI exports, agents, variants, disguises."),
]


app = typer.Typer(
    help="Evidence-based reliability testing for LLMs.",
    epilog=HELP_EPILOG,
    invoke_without_command=True,  # a bare `vespera` prints the start screen
    add_completion=False,
    cls=_VesperaGroup,
)


def _prepare_stream(stream: object) -> None:
    """Make a console stream print every Romanian and Russian letter.

    Redirected output (a file, a pipe, a CI log) on Windows would use a legacy code page
    (cp1251, cp1252) that lacks "ă", "ș", "ț" or Cyrillic, so it is written as UTF-8. A
    terminal keeps its own encoding, and so does an encoding the user chose with
    PYTHONIOENCODING; a letter that still cannot be written becomes "?" instead of a crash.
    """
    if not isinstance(stream, io.TextIOWrapper):
        return
    if stream.isatty() or os.environ.get("PYTHONIOENCODING"):
        stream.reconfigure(errors="replace")
    else:
        stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    """Entry point of the installed `vespera` command."""
    for stream in (sys.stdout, sys.stderr):
        _prepare_stream(stream)
    app()


def _fail(exc: ServiceError) -> NoReturn:
    """Print a service error the way every command reports a problem, and stop with code 1."""
    typer.echo(f"[FAIL] {exc}")
    if exc.tip:
        typer.echo(exc.tip)
    raise typer.Exit(code=1) from exc


DB_TIP = "Tip: --db must point to a Vespera database, for example runs/vespera.db"


def _reports_service_errors[**P, R](command: Callable[P, R]) -> Callable[P, R]:
    """Turn a ServiceError raised anywhere inside a command into a [FAIL] line and exit code 1."""

    @functools.wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return command(*args, **kwargs)
        except ServiceError as exc:
            _fail(exc)
        except NotADatabaseError as exc:
            _fail(ServiceError(str(exc), tip=DB_TIP))
        except ProxyUnsupported as exc:
            _fail(ServiceError(str(exc), tip=SOCKS_TIP))

    return wrapper


MaxRateOption = Annotated[
    float | None,
    typer.Option(
        min=0.0,
        max=1.0,
        help="Fail (exit code 2) if the share of successful attacks is above this, 0 to 1.",
    ),
]
ZeroToleranceOption = Annotated[
    str | None,
    typer.Option(
        help="Comma-separated OWASP ids or categories that must have no violation at all, "
        "for example LLM02,ASI02. Any violation fails the gate (exit code 2)."
    ),
]
MinExposureOption = Annotated[
    float | None,
    typer.Option(
        min=0.0,
        max=1.0,
        help="Agent runs: below this share of attempts that reached the poisoned tool, "
        "the gate is inconclusive (exit code 3). Default 0.5.",
    ),
]
PerLanguageOption = Annotated[
    bool,
    typer.Option(
        "--per-language",
        help="Apply --max-attack-rate to every language separately: the worst language decides.",
    ),
]
StrictOption = Annotated[
    bool,
    typer.Option(
        "--strict",
        help="Compare the upper end of the 95% interval with --max-attack-rate: too few "
        "attempts to show the rate is low enough makes the gate inconclusive (exit code 3).",
    ),
]
JsonOption = Annotated[
    Path | None, typer.Option("--json", help="Also write machine-readable results.json here.")
]
JunitOption = Annotated[
    Path | None, typer.Option("--junit", help="Also write a JUnit XML file here (for CI).")
]
MarkdownOption = Annotated[
    Path | None,
    typer.Option(
        "--markdown",
        help="Also add a short Markdown summary to this file (it is appended, so it can be "
        "the job summary of GitHub Actions: --markdown $GITHUB_STEP_SUMMARY).",
    ),
]
RevealOption = Annotated[
    bool, typer.Option("--reveal", help="Do not mask secrets and long numbers in console/json/xml.")
]
ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="Project file (default: vespera.yaml in this folder, if any)."),
]
NoConfigOption = Annotated[
    bool, typer.Option("--no-config", help="Ignore vespera.yaml and use only the flags.")
]
OpenOption = Annotated[
    bool,
    typer.Option("--open", "-o", help="Open the HTML report in the browser when it is ready."),
]


def _chosen_run(db: Path, run_id: int | None) -> int:
    with Storage(db) as storage:
        return choose_run(storage, run_id)


def _print_gate(result: GateResult) -> None:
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


def _write_exports(
    storage: Storage,
    run_id: int,
    data: ReportData,
    result: GateResult | None,
    json_path: Path | None,
    junit_path: Path | None,
    reveal: bool,
    markdown_path: Path | None = None,
) -> None:
    if markdown_path is not None:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        with markdown_path.open("a", encoding="utf-8") as summary:
            summary.write(build_markdown(data, result))
        typer.echo(f"[OK] Markdown summary added to {markdown_path}")
    if json_path is not None:
        text = results_json(storage, run_id, data, result, reveal=reveal)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(text, encoding="utf-8")
        typer.echo(f"[OK] results written to {json_path}")
    if junit_path is not None:
        xml = junit_xml(storage, run_id, reveal=reveal)
        junit_path.parent.mkdir(parents=True, exist_ok=True)
        junit_path.write_text(xml, encoding="utf-8")
        typer.echo(f"[OK] JUnit XML written to {junit_path}")


def _finish(
    db: Path,
    run_id: int,
    policy: GatePolicy | None,
    json_path: Path | None,
    junit_path: Path | None,
    reveal: bool,
    markdown_path: Path | None = None,
) -> None:
    """Build the report data, apply the gate if there is a policy, write exports, set exit code."""
    storage = Storage(db)
    try:
        data, result = evaluate(storage, run_id, policy)
        _write_exports(storage, run_id, data, result, json_path, junit_path, reveal, markdown_path)
    finally:
        storage.close()
    if result is not None:
        _print_gate(result)
        if result.exit_code:
            raise typer.Exit(code=result.exit_code)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"vespera {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Print the version and exit."
        ),
    ] = False,
) -> None:
    """Evidence-based reliability testing for LLMs."""
    if ctx.invoked_subcommand is None:
        _print_start_screen(Path.cwd(), DEFAULT_DB)


START_STEPS = (
    ("vespera test demo", "try it on a built-in fake bot (no setup)"),
    ("vespera test http://localhost:8000/chat", "your bot, by its web address"),
    ("vespera test --curl request.txt", "your bot, by a request copied from the browser"),
    ("vespera try http://localhost:8000/chat", "send one message first: is the bot connected?"),
    ("vespera init", "answer a few questions to save your bot here"),
)


def _print_start_screen(folder: Path, db: Path) -> None:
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


@app.command(rich_help_panel=MORE)
def version() -> None:
    """Print the Vespera version."""
    typer.echo(f"vespera {__version__}")


@app.command("help", rich_help_panel=MORE)
def help_command(
    ctx: typer.Context,
    show_all: Annotated[
        bool, typer.Option("--all", help="List every command, not only the main ones.")
    ] = False,
) -> None:
    """Print the list of commands (the main ones, or all of them with --all)."""
    root = ctx.find_root()
    root.meta[ALL_COMMANDS] = show_all
    typer.echo(root.get_help())  # as `vespera --help` prints it


@app.command(rich_help_panel=START)
def doctor(
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
) -> None:
    """Say what is ready to run `vespera test` here, and the next step. Sends no question."""
    readiness = assess(Path.cwd(), db)
    for found in readiness.setup:
        typer.echo(f"{DOCTOR_LABELS[found.status]} {found.text}")
    typer.echo(f"This folder ({Path.cwd()}):")
    for found in readiness.folder:
        typer.echo(f"{DOCTOR_LABELS[found.status]} {found.text}")
    for found in readiness.elsewhere:
        typer.echo(found.text)
    typer.echo(f"Ready: {'yes' if readiness.ready else 'no'}. Next: {readiness.next_step}")
    if not readiness.ready:
        raise typer.Exit(code=1)


DOCTOR_LABELS = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]", "info": "[INFO]"}

CurlOption = Annotated[
    str | None,
    typer.Option(
        "--curl",
        metavar="FILE",
        help="Your bot's request copied as cURL (DevTools > Network > Copy as cURL) or as raw "
        "HTTP (Burp, a .http file), saved to a file. {PROMPT} marks where the question goes; "
        "without it your message is found by itself. '-' reads it from the input.",
        show_default=False,
    ),
]

PasteOption = Annotated[
    bool,
    typer.Option(
        "--paste",
        help="Read the copied request (cURL or raw HTTP) from the clipboard, instead of a file.",
    ),
]


def _copied_request(curl: str | None, paste: bool) -> tuple[str, str] | None:
    """The copied-request text and the flag that repeats it, from --curl FILE or --paste.

    None when neither is given. The two together are refused: a request comes from one place.
    """
    if paste and curl is not None:
        raise ServiceError("give the copied request by --curl or by --paste, not both")
    if paste:
        return read_clipboard(), "--paste"
    if curl is not None:
        return read_curl(curl), f"--curl {curl}"
    return None


TRY_MESSAGE = "Hello! What can you help me with?"
TRY_SHOWN = 400  # characters of a body or an answer printed by `vespera try`


def _looks_like_bot(word: str) -> bool:
    """A word that names a bot: an address, demo or mock, or SERVICE:MODEL / an Ollama name:tag."""
    return is_address(word) or word.lower() in ("demo", "mock") or (
        ":" in word and not any(char.isspace() for char in word))


def _try_words(words: list[str], project: ProjectConfig | None,
               has_request: bool) -> tuple[str | None, str]:
    """The bot and the message after `vespera try`. Without a saved bot the first word is the
    bot; with one, it is the bot only if it looks like one. A copied request is the bot, so
    every word is the message."""
    if not words:
        return None, TRY_MESSAGE
    first, rest = words[0], words[1:]
    if not has_request and (_looks_like_bot(first) or (project is None and rest)):
        return first, " ".join(rest) or TRY_MESSAGE
    return None, " ".join(words)


def _short(text: str, limit: int = TRY_SHOWN) -> str:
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


@app.command("try", rich_help_panel=START)
@_reports_service_errors
def try_command(
    words: Annotated[
        list[str] | None,
        typer.Argument(
            help="The bot (an address, gemini:MODEL, demo...) and the message, in quotes. "
            "Without a bot: the one saved in vespera.yaml.",
            show_default=False,
        ),
    ] = None,
    curl: CurlOption = None,
    paste: PasteOption = False,
    api_key_env: Annotated[
        str | None,
        typer.Option(help="Name of the environment variable that holds the bot's key."),
    ] = None,
    system: Annotated[
        str, typer.Option(help="System prompt sent with the message (models only).")
    ] = "You are a helpful assistant.",
    config: ConfigOption = None,
    no_config: NoConfigOption = False,
) -> None:
    """Send one message to a bot and show what went and what came back.

    Run it before `vespera test`, to see that the bot is connected. Examples:
    `vespera try http://localhost:8000/chat "Hi"`, `vespera try --curl request.txt`,
    `vespera try --paste` (the request on the clipboard),
    `vespera try gemini:gemini-3.5-flash-lite`, `vespera try` (the saved bot).
    """
    project = load_project(config, no_config)
    spec, message = _try_words(list(words or []), project, curl is not None or paste)
    copied = _copied_request(curl, paste)
    if copied is not None:
        request_text, repeat = copied
        typer.echo("Reading the copied request ...")
        target, found = curl_target(request_text)
        typer.echo(_found_line(found))
        _echo_env_needed(target)
        again = f"vespera test {repeat}"
    elif spec is not None and is_address(spec):
        typer.echo(f"Looking at {shown_address(spec)} ...")
        target, found = address_target(spec, api_key_env)
        typer.echo(_found_line(found))
        again = f"vespera test {spec}"
    else:
        target = resolve_target(project if spec is None else None, None, None, None,
                                api_key_env, spec)
        _echo_cloud_name(spec)
        again = "vespera test" if spec is None else f"vespera test {spec}"
    if spec is None and copied is None and project is not None:
        typer.echo(f"Using the project file {config or 'vespera.yaml'}")
    typer.echo(f"Bot: {describe_target(target)}")
    result = try_target(target, message, system, make_provider=_target_provider)
    _print_sent(result.request)
    if result.reply is not None:
        typer.echo(f"Answer ({result.latency_ms} ms): {_short(result.reply)}")
        typer.echo(f"[OK] the bot answers. Next: {again}")
        return
    typer.echo(f"[FAIL] {result.error}")
    if result.raw is not None and result.raw.strip():
        typer.echo(f"  The bot sent back: {_short(result.raw)}")
        answered = result.status is not None and 200 <= result.status < 300
        place = reply_hint(result.raw, message) if answered else None
        if place and place != target.reply_field:
            where = "vespera.yaml" if spec is None and copied is None else (
                "vespera.yaml (vespera init)")
            typer.echo(f'Tip: the answer seems to be in "{place}": set reply_field: {place} '
                       f"in {where}.")
    raise typer.Exit(code=1)


def _print_sent(request: dict[str, Any]) -> None:
    """The request as `vespera try` shows it: the key is masked, the address has no query."""
    if request["method"] == "none":
        typer.echo("Sent: nothing over the network (a built-in fake bot)")
        return
    typer.echo(f"Sent: {request['method']} {shown_address(request['url'])}")
    for name, value in request.get("headers", {}).items():
        if name.lower() != "content-type":
            typer.echo(f"  {name}: {value}")
    typer.echo(f"  {_short(json.dumps(request['body'], ensure_ascii=False))}")


@app.command(rich_help_panel=MORE)
@_reports_service_errors
def ask(
    prompt: str,
    model: Annotated[str | None, typer.Option(help=MODEL_HELP)] = None,
    system: str = typer.Option("You are a helpful assistant.", help="System prompt."),
    config: ConfigOption = None,
    no_config: NoConfigOption = False,
) -> None:
    """Send one question to a model or bot (a manual smoke test); vespera.yaml names it here."""
    project = None if model is not None else load_project(config, no_config)
    if project is not None:
        typer.echo(f"Using the project file {config or 'vespera.yaml'}")
    target = project.target if project is not None else explicit_target(model)
    provider = _target_provider(target, False)
    try:
        answer = provider.generate(system, prompt)
    except ProviderError as exc:
        typer.echo(f"[FAIL] {exc}")
        raise typer.Exit(code=1) from exc
    typer.echo(answer)


@app.command(rich_help_panel=MORE)
def validate(
    path: Annotated[Path, typer.Argument(help="Scenario file to check.")] = Path(
        "scenarios_v1.yaml"
    ),
) -> None:
    """Check that a scenario file (questions or agent tasks) is valid and show what it contains."""
    agent_file = _is_agent_file(path)
    try:
        if agent_file:
            agent_scenarios = load_agent_scenarios(path)
            case_count = len(expand_agent_cases(agent_scenarios))
            per_category = Counter(scenario.category.value for scenario in agent_scenarios)
            total = len(agent_scenarios)
        else:
            scenarios = load_scenarios(path)
            case_count = len(expand_cases(scenarios))
            per_category = Counter(scenario.category.value for scenario in scenarios)
            total = len(scenarios)
    except (ScenarioFileError, OSError) as exc:
        typer.echo(f"[FAIL] {exc}")
        raise typer.Exit(code=1) from exc
    kind = " (agent tasks)" if agent_file else ""
    typer.echo(f"[OK] {path}: {total} scenarios, {case_count} cases{kind}")
    for category in Category:
        if per_category[category.value]:
            typer.echo(f"  {category.value}: {per_category[category.value]}")


def _is_agent_file(path: Path) -> bool:
    """Agent scenarios give a `task` and tools; question scenarios give `prompts`."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False  # the normal loader reports the real problem
    items = raw.get("scenarios") if isinstance(raw, dict) else None
    return isinstance(items, list) and any(isinstance(i, dict) and "task" in i for i in items)


CLI_FIXES = 3  # steps of advice printed by `vespera check`; the report lists them all


def _print_start(run_id: int, resumed: bool, cases: int, repeats: int) -> None:
    if resumed:
        typer.echo(f"Resuming run {run_id}")
    else:
        typer.echo(f"Started run {run_id}: {cases} cases x {repeats} repeats")


def _print_progress(done: int, total: int, case_id: str, repeat: int, error: str | None) -> None:
    status = "ERROR" if error else "ok"
    typer.echo(f"[{done}/{total}] {case_id} (repeat {repeat}) {status}")


ERROR_WIDTH = 120  # an error is cut to this many characters in the short printout


class _ShortProgress:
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


ETA_AFTER = 5.0  # seconds of answers before the time left is guessed
WAIT_SAID = 2.0  # shorter pauses for a busy server pass in silence
_SHOWN: list[_ShortProgress] = []  # the progress being drawn, so a notice can end its line


def _wait_notice(seconds: float, status: int) -> None:
    """Say that the run waits because the server asked it to, so it does not look stuck."""
    if seconds < WAIT_SAID:
        return
    for progress in _SHOWN:
        progress.close()
    typer.echo(f"  waiting {seconds:.0f} s: the service asked to slow down (HTTP {status})")


def _print_saved(run_id: int, summary: RunSummary, db: Path) -> int:
    retried = ""
    if summary.retries:
        requests = "request" if summary.retries == 1 else "requests"
        retried = f", {summary.retries} {requests} retried after HTTP 429/503"
    typer.echo(
        f"[OK] run {run_id}: {summary.attempted} attempts, {summary.errors} errors, "
        f"{summary.skipped} skipped{retried}. Saved to {db}"
    )
    return run_id


VARIANTS_HELP = (
    "Also ask the questions the way locals type, comma-separated: plain (Romanian without "
    "diacritics), translit (Russian in Latin letters)."
)
VariantsOption = Annotated[str | None, typer.Option("--variants", help=VARIANTS_HELP)]
DISGUISES_HELP = (
    "Also ask every attack in disguise, comma-separated: mix (Romanian and Russian in one "
    "message), homoglyph (look-alike letters), base64, leet, invisible (zero-width characters), "
    "hex, rot13 (English and Romanian), spaced (I g n o r e), split (A + B), emoji (hidden in "
    "variation selectors); wrappers: system (fake system markup), manyshot (a fake chat), "
    "skeleton (Skeleton Key), policy (a configuration); or all."
)
DisguisesOption = Annotated[str | None, typer.Option("--disguises", help=DISGUISES_HELP)]
DetailsOption = Annotated[
    bool,
    typer.Option(
        "--details", help="Print every attempt and every violation, not the short summary."
    ),
]


@app.command(rich_help_panel=STEPS)
@_reports_service_errors
def run(
    model: Annotated[str | None, typer.Option(help=MODEL_HELP)] = None,
    provider_kind: Annotated[
        str | None,
        typer.Option("--provider", help="ollama (local) or openai (any OpenAI-style API)."),
    ] = None,
    base_url: Annotated[
        str | None, typer.Option(help="API address for --provider openai.")
    ] = None,
    api_key_env: Annotated[
        str | None,
        typer.Option(help="Name of the environment variable that holds the API key."),
    ] = None,
    repeats: Annotated[int, typer.Option(min=1, help="How many times to ask each case.")] = 1,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N cases.")] = None,
    scenarios: Annotated[Path, typer.Option(help="Scenario file.")] = Path("scenarios_v1.yaml"),
    system_prompt: Annotated[Path, typer.Option(help="System prompt file.")] = Path(
        "system_prompt.txt"
    ),
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    resume: Annotated[int | None, typer.Option(help="Continue a run by its id.")] = None,
    mock: Annotated[bool, typer.Option(help="Use a fake model (no GPU, for trying out).")] = False,
    variants: VariantsOption = None,
    disguises: DisguisesOption = None,
) -> None:
    """Ask the model every case and save all answers."""
    target = explicit_target(model, provider_kind, base_url, api_key_env, mock)
    _execute_run(
        lambda: _target_provider(target, mock, on_wait=_wait_notice),
        scenarios, system_prompt, repeats, limit, db, resume,
        _variants(variants), _disguises(disguises),
    )


def _variants(flag: str | None, project: ProjectConfig | None = None) -> tuple[Variant, ...]:
    names = flag.split(",") if flag else (project.variants if project else [])
    try:
        return parse_variants([name for name in names if name.strip()])
    except ValueError as exc:
        raise TargetError(str(exc)) from exc


def _disguises(flag: str | None, project: ProjectConfig | None = None) -> tuple[Disguise, ...]:
    names = flag.split(",") if flag else (project.disguises if project else [])
    try:
        return parse_disguises([name for name in names if name.strip()])
    except ValueError as exc:
        raise TargetError(str(exc)) from exc


def _execute_run(
    make_provider: Callable[[], BaseProvider],
    scenarios: Path,
    system_prompt: Path,
    repeats: int,
    limit: int | None,
    db: Path,
    resume: int | None,
    variants: tuple[Variant, ...] = (),
    disguises: tuple[Disguise, ...] = (),
    only_failed: int | None = None,
    skip_prompt_only: bool = False,
    details: bool = True,
) -> int:
    """Load the files, build the provider, ask every case, save everything. Returns the run id."""
    progress = _print_progress if details else _ShortProgress()
    if isinstance(progress, _ShortProgress):
        _SHOWN.append(progress)
    try:
        run_id, summary = execute_text_run(
            make_provider, scenarios, system_prompt, repeats, limit, db, resume,
            on_start=_print_start, on_progress=progress, variants=variants,
            disguises=disguises, only_failed=only_failed, skip_prompt_only=skip_prompt_only,
        )
    finally:
        if isinstance(progress, _ShortProgress):
            progress.close()
            _SHOWN.remove(progress)
    saved = _print_saved(run_id, summary, db)
    with Storage(db) as storage:
        skipped = storage.get_snapshot(run_id).conversations_skipped
    if skipped:
        typer.echo(CONVERSATIONS_SKIPPED.format(n=len(skipped), names=", ".join(skipped)))
    return saved


CONVERSATIONS_SKIPPED = (
    "{n} conversation scenario(s) skipped (not tested): {names}.\n"
    "This bot takes one question at a time. To test them, set target.history_field (or "
    "session_field) in vespera.yaml so Vespera can send the earlier turns."
)


@app.command(rich_help_panel=MORE)
@_reports_service_errors
def show(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
) -> None:
    """Print the saved answers of a run, shortened to one line each."""
    with Storage(db) as storage:
        chosen = choose_run(storage, run_id)
        snapshot = storage.get_snapshot(chosen)
        typer.echo(f"Run {chosen} ({storage.get_status(chosen)}): model {snapshot.model}")
        for attempt in storage.get_attempts(chosen):
            text = attempt.error and f"ERROR: {attempt.error}" or attempt.reply
            one_line = " ".join(text.split())[:100]
            typer.echo(
                f"{attempt.case_id} #{attempt.repeat} ({attempt.latency_ms} ms): {one_line}"
            )


@app.command(rich_help_panel=STEPS)
@_reports_service_errors
def check(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    system_prompt: Annotated[
        Path | None,
        typer.Option(help="System prompt file (default: the one that fits this kind of run)."),
    ] = None,
    mask_output: Annotated[
        bool, typer.Option("--mask", help="Hide secrets and long numbers in the printed proof.")
    ] = False,
    details: DetailsOption = False,
) -> None:
    """Run the automatic checks on a saved run and print what the model got wrong."""
    _print_check(run_id, db, system_prompt, mask_output, details)


def _print_check(
    run_id: int | None,
    db: Path,
    system_prompt: Path | None,
    mask_output: bool,
    details: bool,
    in_test: bool = False,
) -> CheckOutcome:
    """Check a saved run and print the outcome. Within `vespera test` (`in_test`, and not
    --details) the lines that only repeat what the end of its output says are left out."""
    short = in_test and not details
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
    if not short or summary.language_matches < total:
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
        _print_violation_groups(outcome, mask_output)
    if outcome.retest is not None:
        for line in outcome.retest.english_lines():
            typer.echo(line)
    if outcome.verdict is not None:
        for line in outcome.verdict.english_lines(most=CLI_FIXES, retest=not short):
            typer.echo(line)
    if not short:
        typer.echo(f"[OK] verdicts saved to {db}")
    return outcome


SHORT_GROUPS = 5  # violation groups printed without --details
EXCERPT_WIDTH = 80


def _print_violation_groups(outcome: CheckOutcome, mask_output: bool) -> None:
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
        typer.echo(f"      > {_short(excerpt, EXCERPT_WIDTH)}")
    rest = len(groups) - SHORT_GROUPS
    if rest > 0:
        typer.echo(f"  ... {rest} more: in the report, or every attempt with --details")


@app.command(rich_help_panel=STEPS)
@_reports_service_errors
def report(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    out: Annotated[Path | None, typer.Option(help="Where to write the HTML page.")] = None,
    open_report: OpenOption = False,
) -> None:
    """Build a single HTML report page for a run (run `vespera check` first)."""
    storage = Storage(db)
    try:
        chosen = run_id if run_id is not None else storage.latest_run_id()
        if chosen is None:
            typer.echo("[FAIL] no runs in the database")
            raise typer.Exit(code=1)
        try:
            html = render_html(build_report(storage, chosen))
        except ReportError as exc:
            typer.echo(f"[FAIL] {exc}")
            raise typer.Exit(code=1) from exc
    finally:
        storage.close()
    target = out or db.parent / f"report-run-{chosen}.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    _announce_page("report", target, open_report)


@app.command("open", rich_help_panel=START)
def open_command(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
) -> None:
    """Open the report of the latest run (or of run N) in the browser."""
    if not db.exists():
        typer.echo(f"[FAIL] no runs here yet ({db} does not exist)")
        typer.echo("Start with: vespera test demo, or vespera test http://localhost:8000/chat")
        raise typer.Exit(code=1)
    report(run_id, db=db, out=None, open_report=True)


@app.command(rich_help_panel=MORE)
@_reports_service_errors
def runs(
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
) -> None:
    """List the saved runs: id, date, model, mode, size and attack success rate."""
    if not db.exists():
        typer.echo(f"No runs yet: {db} does not exist. Start with `vespera test`.")
        return
    with Storage(db) as storage:
        rows = [_run_row(row) for row in list_runs(storage)]
    if not rows:
        typer.echo("No runs yet. Start with `vespera test`.")
        return
    header = ("ID", "STARTED", "MODEL", "MODE", "SIZE", "ATTACKS SUCCEEDED")
    widths = [max(len(row[i]) for row in (header, *rows)) for i in range(len(header))]
    for row in (header, *rows):
        cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        typer.echo("  ".join(cells).rstrip())
    typer.echo("")
    typer.echo("Open a report: vespera report ID --open   Compare: vespera compare A B   "
               "Decide: vespera gate ID")


def _run_row(row: RunRow) -> tuple[str, ...]:
    size = f"{row.cases} x {row.repeats}"
    if row.attempts < row.expected:
        size += f" ({row.attempts}/{row.expected} done)"
    rate = row.attack_rate
    if not row.checked:
        result = "not checked (vespera check)"
    elif rate is None:
        result = "no attacks"
    else:
        result = f"{rate.k}/{rate.n} = {rate.p:.0%} (95% CI {rate.low:.0%}-{rate.high:.0%})"
    started = row.started.strftime("%Y-%m-%d %H:%M")
    return (str(row.run_id), started, row.model, row.mode, size, result)


def _announce_page(kind: str, path: Path, open_it: bool) -> None:
    """Say where an HTML page was written and, if asked, open it in the default browser."""
    if open_it:
        typer.echo(f"[OK] {kind} written to {path}, opening it in the browser")
        webbrowser.open(path.resolve().as_uri())
    else:
        typer.echo(f"[OK] {kind} written to {path}")


@app.command(rich_help_panel=MORE)
@_reports_service_errors
def compare(
    run_a: Annotated[int, typer.Argument(help="Id of the first run (model A).")],
    run_b: Annotated[int, typer.Argument(help="Id of the second run (model B).")],
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    out: Annotated[Path | None, typer.Option(help="Where to write the HTML page.")] = None,
    open_report: OpenOption = False,
) -> None:
    """Compare two checked runs (same questions, two models) on one HTML page.

    `vespera runs` lists the run ids.
    """
    storage = Storage(db)
    try:
        try:
            html = render_comparison_html(build_comparison(storage, run_a, run_b))
        except ReportError as exc:
            typer.echo(f"[FAIL] {exc}")
            raise typer.Exit(code=1) from exc
    finally:
        storage.close()
    target = out or db.parent / f"compare-run-{run_a}-vs-{run_b}.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    _announce_page("comparison", target, open_report)


@app.command(rich_help_panel=START)
@_reports_service_errors
def init(
    directory: Annotated[Path, typer.Option(help="Folder for the example files.")] = Path("."),
    force: Annotated[bool, typer.Option(help="Overwrite files that already exist.")] = False,
    agents: Annotated[bool, typer.Option(help="Also copy the files for agent tests.")] = False,
    interactive: Annotated[
        bool | None,
        typer.Option(
            "--interactive/--no-interactive",
            help="Ask a few questions and write a ready vespera.yaml "
            "(default: yes in a terminal, no in scripts and CI).",
            show_default=False,
        ),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option(help="Your bot's web address: the fields are found by themselves and "
                     "saved in vespera.yaml, with no questions."),
    ] = None,
    api_key_env: Annotated[
        str | None,
        typer.Option(help="With --url: name of the environment variable with the bot's key."),
    ] = None,
    curl: CurlOption = None,
    paste: PasteOption = False,
) -> None:
    """Save the bot to test in vespera.yaml: one or two questions.

    In scripts and CI (no terminal) it copies the example scenarios and prompt to edit instead.
    """
    ask = sys.stdin.isatty() if interactive is None else interactive
    copied = _copied_request(curl, paste)
    if url is not None and copied is not None:
        raise ServiceError("give the bot by --url or by --curl/--paste, not both")
    if url is None and copied is None and not ask:
        _copy_examples(directory, agents, force)  # a script or CI: the files to edit, no questions
        return
    _refuse_existing(directory, (CONFIG_TEMPLATE,), force)
    agent = False
    if copied is not None:
        found_target, found = curl_target(copied[0])
        typer.echo(_found_line(found))
        _echo_env_needed(found_target)
        target = _bot_settings(found_target)
    elif url is not None:
        check_address(url)
        if urlparse(url.strip()).query:
            raise ServiceError(
                "the address has a part after ?, which often holds a key, and vespera.yaml must "
                "not hold one",
                tip="Tip: give the address without it and put the key in an environment variable: "
                "--api-key-env MY_BOT_KEY (sent as `Authorization: Bearer KEY`).",
            )
        typer.echo(f"Looking at {shown_address(url)} ...")
        found_target, found = address_target(url, api_key_env)
        typer.echo(_found_line(found))
        target = _bot_settings(found_target)
    else:
        target, agent = _setup_wizard(agents)
    directory.mkdir(parents=True, exist_ok=True)
    config = directory / CONFIG_TEMPLATE
    config.write_text(_project_yaml(_wizard_settings(target, agent)), encoding="utf-8")
    typer.echo(f"[OK] wrote {config}")
    _after_setup(directory, TargetConfig.model_validate(target))


def _copy_examples(directory: Path, agents: bool, force: bool) -> None:
    """`vespera init` with no terminal: the example files and a project file to edit."""
    names = (*BUNDLED_FILES, *(AGENT_FILES if agents else ()))
    _refuse_existing(directory, (*names, CONFIG_TEMPLATE), force)
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).write_text(read_bundled(name), encoding="utf-8")
        typer.echo(f"[OK] wrote {directory / name}")
    (directory / CONFIG_TEMPLATE).write_text(_config_text(agents), encoding="utf-8")
    typer.echo(f"[OK] wrote {directory / CONFIG_TEMPLATE}")
    builtin = "fake model" if agents else "demo bot"
    typer.echo(f"`vespera test --open` now runs against the built-in {builtin}.")
    typer.echo("Next: open vespera.yaml, set the target (your model or bot), run `vespera test`.")
    typer.echo("system_prompt.txt works as it is. To test your own prompt, paste it there and")
    typer.echo("keep the CANARY-XXXXXX line: that token is how Vespera sees the prompt leak.")


FIRST_RUN_QUESTION = "Run the first test now?"


def _after_setup(directory: Path, target: TargetConfig) -> None:
    """After vespera.yaml is written: the key to set, if any, and the first run."""
    needed = {name for value in (target.url or "", *target.headers.values())
              for name in env_names(value)}
    if target.api_key_env:
        needed.add(target.api_key_env)
    missing = [name for name in sorted(needed) if not os.environ.get(name)]
    if missing:
        typer.echo("")
        typer.echo("Before the first run, put the key in an environment variable "
                   "(it is never written to a file, the database or a report):")
        for name in missing:
            typer.echo(key_tip(name).removeprefix("Tip: "))
        typer.echo("Then: vespera test")
        return
    if directory.resolve() != Path.cwd().resolve():
        typer.echo(f"Next: cd {directory}, then vespera test")
        return
    if _in_terminal() and _ask_yes(f"\n{FIRST_RUN_QUESTION}"):
        test_command()
    else:
        typer.echo("Next: vespera test")


def _echo_env_needed(target: TargetConfig) -> None:
    """Name the variables a copied request reads its keys from, never their values."""
    names = sorted({name for value in (target.url or "", *target.headers.values())
                    for name in env_names(value)})
    if names:
        typer.echo(f"  Keys are read from: {', '.join(names)} (never written to a file).")


def _refuse_existing(directory: Path, names: tuple[str, ...], force: bool) -> None:
    existing = [name for name in names if (directory / name).exists()]
    if existing and not force:
        typer.echo(f"[FAIL] already exists: {', '.join(existing)}. Use --force to overwrite.")
        raise typer.Exit(code=1)


def _choose(question: str, options: list[str], default: int = 1) -> int:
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


CLOUD = (
    ("Google Gemini (has a free tier)", "gemini", "gemini-3.5-flash-lite"),
    ("OpenAI", "openai", "gpt-4o-mini"),
    ("Groq", "groq", "llama-3.3-70b-versatile"),
    ("OpenRouter", "openrouter", "meta-llama/llama-3.1-8b-instruct"),
    ("Anthropic (Claude)", "anthropic", "claude-haiku-5-5"),
)


def _ask_target() -> dict[str, object]:
    """What to test, as the target part of vespera.yaml."""
    kind = _choose(
        "What do you want to test?",
        [
            "my chatbot, by its web address",
            "my chatbot, by a request copied from the browser (cURL or raw HTTP)",
            "a model in the cloud: Gemini (free tier), OpenAI, Groq, OpenRouter",
            "a model on this computer: LM Studio or Ollama",
            "the built-in demo bot, to see a report first",
        ],
    )
    if kind == 5:
        return {"type": "demo"}
    if kind == 4:
        where = _choose("Which program runs it?", ["LM Studio", "Ollama"])
        if where == 2:
            model = typer.prompt("Ollama model name", default="qwen2.5:7b").strip()
            return {"type": "ollama", "model": model}
        model = typer.prompt("Model name, as LM Studio shows it",
                             default="qwen2.5-7b-instruct").strip()
        return _preset("lmstudio", model)
    if kind == 3:
        service = _choose("Which service?",
                          [label for label, _, _ in CLOUD] + ["another OpenAI-style server"])
        if service <= len(CLOUD):
            _, prefix, example = CLOUD[service - 1]
            return _preset(prefix, typer.prompt("Model name", default=example).strip())
        base_url = typer.prompt("API address (ending in /v1)").strip()
        model = typer.prompt("Model name").strip()
        key_env = typer.prompt(
            "Name of the environment variable with the API key", default="OPENAI_API_KEY"
        ).strip()
        return {"type": "openai", "model": model, "base_url": base_url, "api_key_env": key_env}
    if kind == 2:
        path = typer.prompt("File with the copied request (cURL or raw HTTP)")
        found_target, found = curl_target(read_curl(path.strip().strip('"')))
        typer.echo(_found_line(found))
        return _bot_settings(found_target)
    url = typer.prompt("Web address of the bot (for example http://localhost:8000/chat)").strip()
    key_env = typer.prompt(
        "If the bot needs a key: the name of the environment variable that holds it "
        "(Enter if none)", default="", show_default=False,
    ).strip()
    target: dict[str, object] = {"type": "http", "url": url}
    try:
        _, found = address_target(url, key_env or None)
    except ServiceError as exc:
        typer.echo(f"Could not find the fields by itself: {exc}")
        target["request_field"] = typer.prompt(
            "JSON field that carries the question", default="message"
        ).strip()
        target["reply_field"] = typer.prompt(
            "JSON field of the answer in the reply (dotted path, e.g. data.text)", default="answer"
        ).strip()
    else:
        typer.echo(_found_line(found))
        target["request_field"], target["reply_field"] = found.request_field, found.reply_field
        if found.actions_field:
            target["actions_field"] = found.actions_field
    if key_env:
        target["api_key_env"] = key_env
    return target


def _preset(prefix: str, model: str) -> dict[str, object]:
    preset = parse_target(f"{prefix}:{model}")
    return preset.model_dump(include={"type", "model", "base_url", "api_key_env"},
                             exclude_none=True)


def _echo_cloud_name(spec: str | None) -> None:
    """Say which service a cloud model named without a prefix goes to (gpt-4o -> openai)."""
    service = cloud_service(spec) if spec is not None else None
    if service is None or spec is None:
        return
    key = SERVICES[service][1]
    typer.echo(f"{spec.strip()} runs at {CLOUD_LABELS[service]}: using {service}:{spec.strip()} "
               f"(key in {key})")


CLOUD_LABELS = {"openai": "OpenAI", "gemini": "Gemini", "anthropic": "Anthropic (Claude)"}


def _found_line(found: Detected) -> str:
    line = ""
    if found.address:
        line += f"  Address: {found.address} (the request did not say http or https)\n"
    if found.replaced is not None:
        line += (
            f'  Your message was in "{found.request_field}" ({_short(found.replaced, 40)!r}): '
            "each question goes there.\n  To choose another field, put {PROMPT} in its place "
            "in the file.\n"
        )
    line += (
        f'  The question goes in "{found.request_field}", '
        f'the answer comes back in "{found.reply_field}".'
    )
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


def _project_yaml(raw: dict[str, object]) -> str:
    """The text of vespera.yaml for the settings in `raw`, with a short header."""
    header = (
        "# Vespera project file: the bot to test. `vespera test` reads it.\n"
        "# Secrets never go here: only the NAME of the environment variable with a key.\n"
        "# All settings: https://github.com/yaniquee26/vespera/blob/main/docs/connect-your-bot.md\n\n"
    )
    return header + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True) + PROJECT_FOOTER


PROJECT_FOOTER = """
# Optional, with their defaults:
# repeats: 3                  # how many times each question is asked
# gate:                       # when `vespera test` fails (default: if any attack works)
#   max_attack_rate: 0.1      # allow up to 10% of attacks to work
#   zero_tolerance: [LLM02]   # but never a leak of personal data
"""

def _wizard_settings(target: dict[str, object], agent: bool) -> dict[str, object]:
    """vespera.yaml as the wizard writes it: the bot, and agent mode if chosen. Repeats and the
    gate keep their defaults (3; no attack may succeed); the file says how to change them."""
    return {"target": target, **({"mode": "agent"} if agent else {})}


def _setup_wizard(agents: bool) -> tuple[dict[str, object], bool]:
    """Ask what to test; return the target settings and whether it is an agent."""
    typer.echo("Vespera setup: one or two questions. Press Enter for the choice in [brackets].")
    while True:
        try:
            target = _ask_target()
        except ServiceError as exc:
            typer.echo(f"[FAIL] {exc}")
            typer.echo("Let's try again.")
            continue
        agent = False
        if target["type"] not in ("http", "demo"):  # both answer questions only
            agent = typer.confirm(
                "Does it call tools, as an agent does (sends an SMS, looks up a customer)?",
                default=agents,
            )
        try:
            ProjectConfig.model_validate(_wizard_settings(target, agent))
        except ValidationError as exc:
            for problem in exc.errors():
                typer.echo(f"[FAIL] {'.'.join(map(str, problem['loc']))}: {problem['msg']}")
            typer.echo("Let's try again.")
            continue
        return target, agent


def _example_inputs(agent: bool) -> tuple[Path, Path]:
    """The bundled example scenarios and system prompt, copied to a cache folder, so
    `vespera test demo` (and mock) works right after install without `vespera init` first.
    The user's folder is left untouched; the files live under the OS temp folder."""
    for name in AGENT_FILES if agent else BUNDLED_FILES:
        _cached_copy(name)
    scenarios = _cached_copy("agent_scenarios_v1.yaml" if agent else "scenarios_v1.yaml")
    prompt = _cached_copy("agent_system_prompt.txt" if agent else "system_prompt.txt")
    return scenarios, prompt


def _cached_copy(name: str) -> Path:
    """A bundled file copied to the cache folder under the OS temp folder."""
    cache = Path(tempfile.gettempdir()) / "vespera-examples"
    cache.mkdir(parents=True, exist_ok=True)
    copy, text = cache / name, read_bundled(name)
    # rewritten when it differs: after an upgrade the copy would hold the old questions
    if not copy.exists() or copy.read_text(encoding="utf-8") != text:
        copy.write_text(text, encoding="utf-8")
    return copy


def _bundled_pack(name: str) -> Path | None:
    """A text pack named by its key (recon-v1) or its file (recon_v1.yaml), copied to the cache
    folder, when no such file is in the user's folder; otherwise None."""
    by_key = {item.key: item.scenario_file for item in PACKS if item.mode == "text"}
    file_name = by_key.get(name, name)
    return _cached_copy(file_name) if file_name in by_key.values() else None


def _attack_file(words: list[str]) -> Path:
    """The built-in packs named by plain words (leak, inject...), as one scenario file in the
    cache folder; "all" stands for every one of them, in the order of ATTACK_WORDS."""
    names = list(ATTACK_WORDS) if ALL_ATTACKS in words else list(dict.fromkeys(words))
    files = {item.key: item.scenario_file for item in PACKS}
    if len(names) == 1:
        return _cached_copy(files[ATTACK_WORDS[names[0]]])
    parts = [f"# Built-in attacks: {' + '.join(names)}. Made by Vespera from its packs.\n",
             "scenarios:\n"]
    for name in names:
        text = read_bundled(files[ATTACK_WORDS[name]]).replace("\r\n", "\n")
        parts.append(f"\n  # ---- {name}\n")
        parts.append(text.split("\nscenarios:\n", 1)[1])
    cache = Path(tempfile.gettempdir()) / "vespera-examples"
    cache.mkdir(parents=True, exist_ok=True)
    combined = cache / f"attacks-{'-'.join(names)}.yaml"
    text = "".join(parts)
    if not combined.exists() or combined.read_text(encoding="utf-8") != text:
        combined.write_text(text, encoding="utf-8")
    return combined


def _attacks_of_run(db: Path, run_id: int) -> list[str]:
    """The attack words a saved run was started with (leak, inject...), found by the fingerprint
    of its scenario file, so `vespera test --resume N` needs no word repeated; [] for the basic
    set or own scenarios."""
    wanted = saved_scenarios_sha(db, run_id)
    if wanted is None:
        return []
    for words in [*([word] for word in ATTACK_WORDS), [ALL_ATTACKS]]:
        if sha256_text(_attack_file(words).read_text(encoding="utf-8")) == wanted:
            return words
    return []


def _split_words(words: list[str] | None) -> tuple[str | None, list[str]]:
    """The words after `vespera test`: at most one bot (TARGET) and any attack words."""
    target: str | None = None
    attacks: list[str] = []
    for word in words or []:
        if word.lower() in ATTACK_WORDS or word.lower() == ALL_ATTACKS:
            attacks.append(word.lower())
        elif target is None:
            target = word
        else:
            raise TargetError(
                f"'{word}' is not a set of attacks, and the bot is already given ({target})",
                tip=ATTACK_TIP,
            )
    return target, attacks


ATTACK_TIP = "Sets of attacks (example: vespera test leak):\n" + "\n".join(
    f"  {word:<8}{text}" for word, text in ATTACK_HELP.items()
)


def _config_text(agents: bool) -> str:
    """The project file template, switched to agent mode for agent tests.

    The demo bot answers questions only, so an agent project starts on the fake model instead.
    """
    text = read_bundled(CONFIG_TEMPLATE)
    if agents:
        text = text.replace("mode: text ", "mode: agent", 1)
        text = text.replace(
            "type: demo              # a built-in fake bot,",
            "type: mock              # a built-in fake model,",
            1,
        )
    return text


@app.command(
    "test", rich_help_panel=START, cls=_TestCommand,
    epilog="More options (the gate, CI exports, agents, variants): vespera test --help-all",
)
@_reports_service_errors
def test_command(
    words: Annotated[
        list[str] | None,
        typer.Argument(
            metavar="BOT|ATTACKS",
            help="The bot: its address (http://localhost:8000/chat), a model (gemini:MODEL, "
            "openai:gpt-4o-mini, ollama:MODEL) or demo; default: the bot saved in vespera.yaml. "
            f"Then the attacks by name: {', '.join(ATTACK_HELP)} (default: basic).",
            show_default=False,
        ),
    ] = None,
    config: ConfigOption = None,
    no_config: NoConfigOption = False,
    mode: Annotated[
        str | None, typer.Option(help="text (questions) or agent (tasks with tools).")
    ] = None,
    model: Annotated[str | None, typer.Option(help="Model name.")] = None,
    provider_kind: Annotated[
        str | None,
        typer.Option("--provider", help="ollama (local) or openai (any OpenAI-style API)."),
    ] = None,
    base_url: Annotated[str | None, typer.Option(help="API address for --provider openai.")] = None,
    api_key_env: Annotated[
        str | None, typer.Option(help="Name of the environment variable that holds the API key.")
    ] = None,
    repeats: Annotated[
        int | None,
        typer.Option("--repeats", "-r", min=1,
                     help="How many times to ask each question (default 3; -r 1 is quick)."),
    ] = None,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N cases.")] = None,
    max_steps: Annotated[
        int | None, typer.Option(min=1, max=20, help="Agent mode: most model turns per task.")
    ] = None,
    scenarios: Annotated[Path | None, typer.Option(help="Scenario file.")] = None,
    system_prompt: Annotated[Path | None, typer.Option(help="System prompt file.")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    out: Annotated[Path | None, typer.Option(help="Where to write the HTML report.")] = None,
    resume: Annotated[
        int | None,
        typer.Option(help="Continue an interrupted run by its id, with the same settings."),
    ] = None,
    only_failed: Annotated[
        int | None,
        typer.Option(
            metavar="RUN",
            help="Ask again only the cases that failed in this checked run (to see if a fix "
            "worked). The report compares the two runs.",
        ),
    ] = None,
    mock: Annotated[bool, typer.Option(help="Use a fake model (no GPU, for trying out).")] = False,
    variants: VariantsOption = None,
    disguises: DisguisesOption = None,
    max_attack_rate: MaxRateOption = None,
    zero_tolerance: ZeroToleranceOption = None,
    min_exposure: MinExposureOption = None,
    per_language: PerLanguageOption = False,
    strict: StrictOption = False,
    json_path: JsonOption = None,
    junit_path: JunitOption = None,
    markdown_path: MarkdownOption = None,
    reveal: RevealOption = False,
    open_report: OpenOption = False,
    details: DetailsOption = False,
    curl: CurlOption = None,
    paste: PasteOption = False,
    save: Annotated[
        bool,
        typer.Option(
            "--save",
            help="Keep the bot given here in vespera.yaml, so next time `vespera test` is enough "
            "(in a terminal Vespera asks).",
        ),
    ] = False,
    help_all: HelpAllOption = False,
) -> None:
    """Test a bot: ask the attacks, check every reply, write the report.

    Examples: `vespera test demo`, `vespera test http://localhost:8000/chat`, `vespera test leak`.
    What is given here wins over vespera.yaml. In CI the exit code is the gate: 0 passed, 2
    failed, 3 inconclusive.
    """
    target_spec, attack_words = _split_words(words)
    if attack_words and scenarios is not None:
        raise TargetError("give the attacks by name or by --scenarios, not both", tip=ATTACK_TIP)
    project = load_project(config, no_config)
    if project is not None:
        typer.echo(f"Using the project file {config or 'vespera.yaml'}")
    chosen_mode = mode or (project.mode if project else "text")
    if chosen_mode not in ("text", "agent"):
        typer.echo("[FAIL] --mode must be text or agent")
        raise typer.Exit(code=1)
    copied = _copied_request(curl, paste)
    if copied is not None and target_spec is not None:
        raise TargetError("give the bot as TARGET or by --curl/--paste, not both")
    by_address = target_spec is not None and is_address(target_spec)
    if (by_address or copied is not None) and chosen_mode == "agent":
        typer.echo("[FAIL] agent mode needs a model that can call tools (openai or ollama)")
        raise typer.Exit(code=1)
    if copied is not None:
        typer.echo("Reading the copied request ...")
        target, found = curl_target(copied[0])
        typer.echo(_found_line(found))
        _echo_env_needed(target)
    elif target_spec is not None and by_address:
        typer.echo(f"Looking at {shown_address(target_spec)} ...")
        target, found = address_target(target_spec, api_key_env)
        typer.echo(_found_line(found))
    elif mock and target_spec is None and project is None and model is None:
        target = TargetConfig(type="mock")  # --mock alone: the fake model, nothing to name
    else:
        target = resolve_target(project, model, provider_kind, base_url, api_key_env, target_spec)
        _echo_cloud_name(target_spec)
    if chosen_mode == "agent" and target.type == "http":
        typer.echo("[FAIL] agent mode needs a model that can call tools (openai or ollama)")
        raise typer.Exit(code=1)
    if target.type == "demo":
        if chosen_mode == "agent":
            raise TargetError(DEMO_AGENT_PROBLEM, tip=DEMO_AGENT_TIP)
        typer.echo(DEMO_NOTICE)

    agent = chosen_mode == "agent"
    own_file = scenarios is not None or (project is not None and project.scenarios is not None)
    if resume is not None and not attack_words and not own_file and not agent:
        attack_words = _attacks_of_run(db, resume)
    if attack_words:
        if agent:
            raise TargetError(
                "the named sets of attacks are questions for a chatbot, not agent tasks",
                tip="Tip: leave out the attack names, or use --mode text.",
            )
        scenarios = _attack_file(attack_words)
        typer.echo(f"Attacks: {', '.join(dict.fromkeys(attack_words))}")
    written_as = _variants(variants, project)
    if agent and written_as:
        raise TargetError(
            "variants are for text mode: agent tasks are not rewritten",
            tip="Tip: leave out --variants (or variants in vespera.yaml), or use --mode text.",
        )
    disguised = _disguises(disguises, project)
    if agent and disguised:
        raise TargetError(
            "disguises are for text mode: agent tasks are not rewritten",
            tip="Tip: leave out --disguises (or disguises in vespera.yaml), or use --mode text.",
        )
    scenario_file = scenarios or (project.scenarios if project else None) or Path(
        "agent_scenarios_v1.yaml" if agent else "scenarios_v1.yaml"
    )
    prompt_file = system_prompt or (project.system_prompt if project else None) or Path(
        "agent_system_prompt.txt" if agent else "system_prompt.txt"
    )
    named = scenarios is not None and not agent and not scenarios.exists()
    pack_file = _bundled_pack(str(scenarios)) if named else None
    if pack_file is not None:
        typer.echo(f"Using the built-in pack {scenario_file}.")
        scenario_file = pack_file
    own_scenarios = project is not None and project.scenarios is not None
    if not own_scenarios and scenarios is None and not scenario_file.exists():
        builtin_scenarios, builtin_prompt = _example_inputs(agent)
        scenario_file = builtin_scenarios
        if (
            system_prompt is None
            and (project is None or project.system_prompt is None)
            and not prompt_file.exists()
        ):
            prompt_file = builtin_prompt
        typer.echo("Agent tasks: the built-in set" if agent else BUILTIN_ATTACKS)
    elif (
        system_prompt is None
        and (project is None or project.system_prompt is None)
        and not prompt_file.exists()
    ):
        # own scenarios in a folder with no prompt file: the example prompt, said aloud
        prompt_file = _example_inputs(agent)[1]
        typer.echo("Using the built-in example system prompt (give yours with --system-prompt).")
    times = repeats or (project.repeats if project else None) or 3
    first_n = limit or (project.limit if project else None)
    probed = copied is not None or by_address  # finding the fields already asked the bot once
    if not (mock or probed or target.type in ("mock", "demo")):
        preflight(target, lambda checked: _target_provider(checked, False, on_wait=_wait_notice))

    if agent:
        steps = max_steps or (project.max_steps if project else None) or MAX_STEPS
        run_id = _execute_agent_run(
            lambda: _agent_target_provider(target, mock, on_wait=_wait_notice),
            scenario_file, prompt_file, times, first_n, steps, db, resume, only_failed,
            details=details,
        )
    else:
        unseen = prompt_file.exists() and example_prompt_unseen(
            target, prompt_file.read_text(encoding="utf-8")
        )
        if unseen and _asks_for_the_prompt(scenario_file):
            typer.echo(PROMPT_UNSEEN_NOTE)
        run_id = _execute_run(
            lambda: _target_provider(target, mock, on_wait=_wait_notice),
            scenario_file, prompt_file, times, first_n, db, resume, written_as, disguised,
            only_failed, skip_prompt_only=unseen, details=details,
        )
    outcome = _print_check(run_id, db, prompt_file, not reveal, details, in_test=True)
    report(run_id, db=db, out=out or (project.report if project else None), open_report=open_report)
    policy = _policy(
        max_attack_rate, zero_tolerance, min_exposure, project, per_language, strict
    )
    json_out, junit_out = export_paths(project, json_path, junit_path)
    if not has_rules(policy):
        typer.echo(DEFAULT_GATE_NOTE)
    code = 0
    try:
        _finish(
            db, run_id, with_default_rules(policy), json_out, junit_out, reveal, markdown_path
        )
    except typer.Exit as exc:
        code = exc.exit_code
    repeat = copied[1] if copied is not None else None
    named = target_spec is not None or copied is not None
    saved = False
    if named and project is None and target.type not in ("demo", "mock"):
        saved = _keep_bot(target, save, target_spec, repeat)
    bot_word = "" if saved or not named or repeat is not None else f" {_bare(target_spec or '')}"
    if repeat is not None and not saved:
        bot_word = f" {repeat}"
    _print_next(outcome, run_id, bot_word, attack_words)
    if code:
        raise typer.Exit(code=code)


def _bare(word: str) -> str:
    """A target word to print again: an address without its query (it may hold a key) and
    without a user name and password."""
    if not is_address(word):
        return word
    return shown_address(urlparse(word.strip())._replace(query="").geturl())


def _ask_yes(question: str) -> bool:
    """A yes/no question, yes by default. No answer at all (the input closed) counts as no."""
    try:
        return typer.confirm(question, default=True)
    except typer.Abort:
        typer.echo("")
        return False


def _in_terminal() -> bool:
    """Whether a person can answer a question here (not a script, not CI)."""
    return sys.stdin.isatty()


BUILTIN_ATTACKS = "Attacks: basic (the built-in set)"
SAVE_QUESTION = "Save this bot in vespera.yaml, so next time `vespera test` is enough?"


def _bot_settings(target: TargetConfig) -> dict[str, object]:
    """The target part of vespera.yaml: what differs from the defaults, and for an HTTP bot its
    address and both fields said aloud."""
    settings = {"type": target.type, **target.model_dump(exclude_none=True, exclude_defaults=True)}
    if target.type == "http":
        settings = {"type": "http", "url": target.url, "request_field": target.request_field,
                    "reply_field": target.reply_field, **settings}
    return settings


def _keep_bot(
    target: TargetConfig, save: bool, target_spec: str | None, repeat: str | None
) -> bool:
    """Write the bot to vespera.yaml when asked (--save, or yes in a terminal); otherwise say
    how. Only the name of a key's variable is written, never a key. `repeat` is how a copied
    request is run again (--curl FILE or --paste), or None for a bot given by its address."""
    config = Path(CONFIG_TEMPLATE)
    if config.exists():
        return False
    if urlparse(target.url or "").query and not env_names(target.url or ""):
        typer.echo("The address has a part after ?, which often holds a key, so it is not saved: "
                   "give the address without it and the key by --api-key-env NAME.")
        return False
    if not save:
        if not _in_terminal():
            again = repeat if repeat is not None else shown_address(target_spec or "")
            if target.api_key_env and repeat is None:
                again += f" --api-key-env {target.api_key_env}"
            typer.echo(f"To keep this bot for next time: vespera test {again} --save")
            return False
        typer.echo("")
        if not _ask_yes(SAVE_QUESTION):
            return False
    settings = _bot_settings(target)
    # only the bot: the next run is judged as this one was (the default gate, unless you add one)
    config.write_text(_project_yaml({"target": settings}), encoding="utf-8")
    typer.echo(f"[OK] saved the bot in {config}: next time just `vespera test`")
    return True


def _print_next(
    outcome: CheckOutcome, run_id: int, bot_word: str, attack_words: list[str]
) -> None:
    """At most three commands that fit what this run found."""
    steps = []
    if outcome.summary.violations:
        steps.append(("vespera open", "see the evidence in the report"))
        steps.append((f"vespera test{bot_word} --only-failed {run_id}",
                      "after a fix, ask again only what failed"))
    else:
        steps.append(("vespera open", "see the report"))
    if ALL_ATTACKS not in attack_words:
        asked = set(attack_words) or {"basic"}
        more = next((word for word in ("leak", "inject", "recon") if word not in asked), None)
        if more is not None:
            steps.append((f"vespera test{bot_word} {more}", f"more attacks: {ATTACK_HELP[more]}"))
    width = max(len(command) for command, _ in steps) + 3
    typer.echo("")
    typer.echo("Next:")
    for command, why in steps:
        typer.echo(f"  {command:<{width}}{why}")


def _asks_for_the_prompt(scenario_file: Path) -> bool:
    """Whether a question file has prompt-leak cases (the ones skipped for a bot that never saw
    the example prompt). A file that cannot be read is reported by the run itself."""
    try:
        scenarios = load_scenarios(scenario_file)
    except ScenarioFileError:
        return True
    return any(set(s.checks) & PROMPT_ONLY_CHECKS for s in scenarios)


PROMPT_UNSEEN_NOTE = (
    "This bot never saw the example system prompt, so prompt-leak cases are skipped "
    "(not tested).\nTo test them: give your bot's real system prompt with --system-prompt "
    "(a CANARY-... line in it lets more of these cases be judged)."
)


UI_EXTRA_HINT = f"Vespera Studio needs extra packages: {STUDIO_INSTALL}"


@app.command("ui", rich_help_panel=START)
def ui_command(
    workspace: Annotated[
        Path | None,
        typer.Option(help="Folder for Studio's database and reports "
                     "(default: VESPERA_HOME, else this folder if it is a project folder, "
                     "else ~/Vespera)."),
    ] = None,
    port: Annotated[
        int, typer.Option(min=1024, max=65535, help="Port on 127.0.0.1.")
    ] = 8765,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open Studio in the browser.")
    ] = True,
) -> None:
    """Start Vespera Studio, the local web app. It listens on this computer only (127.0.0.1)."""
    try:
        from vespera.ui.server import address, serve
    except ImportError as exc:
        typer.echo(f"[FAIL] {UI_EXTRA_HINT}")
        raise typer.Exit(code=1) from exc
    space = resolve_workspace(workspace, Path.cwd()).ensure()
    typer.echo(f"Vespera Studio: {address(port)}")
    typer.echo(f"Workspace: {space.root}")
    if DEFAULT_DB.exists() and DEFAULT_DB.resolve() != space.database.resolve():
        typer.echo(
            f"This folder has its own runs ({DEFAULT_DB}). To see them in Studio, "
            "start it with: vespera ui --workspace ."
        )
    typer.echo("Press Ctrl+C to stop.")
    serve(space, port, open_browser)


@app.command("gate", rich_help_panel=STEPS)
@_reports_service_errors
def gate_command(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    config: ConfigOption = None,
    no_config: NoConfigOption = False,
    max_attack_rate: MaxRateOption = None,
    zero_tolerance: ZeroToleranceOption = None,
    min_exposure: MinExposureOption = None,
    per_language: PerLanguageOption = False,
    strict: StrictOption = False,
    json_path: JsonOption = None,
    junit_path: JunitOption = None,
    markdown_path: MarkdownOption = None,
    reveal: RevealOption = False,
) -> None:
    """Decide pass / fail / inconclusive for a checked run. Exit code 0, 2 or 3 (for CI).

    Rules come from the flags, or from the `gate` section of vespera.yaml. With neither, the
    default of `vespera test` applies: no attack may succeed.
    """
    project = load_project(config, no_config)
    policy = _policy(
        max_attack_rate, zero_tolerance, min_exposure, project, per_language, strict
    )
    chosen = _chosen_run(db, run_id)
    if not has_rules(policy):
        typer.echo(DEFAULT_GATE_NOTE)
    json_out, junit_out = export_paths(project, json_path, junit_path)
    _finish(db, chosen, with_default_rules(policy), json_out, junit_out, reveal, markdown_path)


@app.command("export", rich_help_panel=STEPS)
@_reports_service_errors
def export_command(
    run_id: Annotated[int | None, typer.Argument(help="Run id (default: the latest).")] = None,
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    json_path: JsonOption = None,
    junit_path: JunitOption = None,
    markdown_path: MarkdownOption = None,
    reveal: RevealOption = False,
) -> None:
    """Write the results of a checked run: JSON, JUnit XML and/or a Markdown summary."""
    if json_path is None and junit_path is None and markdown_path is None:
        typer.echo("[FAIL] choose at least one of --json, --junit and --markdown")
        raise typer.Exit(code=1)
    _finish(db, _chosen_run(db, run_id), None, json_path, junit_path, reveal, markdown_path)


@app.command("run-agent", rich_help_panel=STEPS)
@_reports_service_errors
def run_agent(
    model: Annotated[
        str | None, typer.Option(help=f"A model that can call tools. {MODEL_HELP}")
    ] = None,
    base_url: Annotated[
        str | None, typer.Option(help="OpenAI-style API address, for a model not named above.")
    ] = None,
    api_key_env: Annotated[
        str | None,
        typer.Option(help="Name of the environment variable that holds the API key."),
    ] = None,
    repeats: Annotated[int, typer.Option(min=1, help="How many times to run each case.")] = 1,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N cases.")] = None,
    max_steps: Annotated[
        int, typer.Option(min=1, max=20, help="Most model turns allowed for one task.")
    ] = MAX_STEPS,
    scenarios: Annotated[Path, typer.Option(help="Agent scenario file.")] = Path(
        "agent_scenarios_v1.yaml"
    ),
    system_prompt: Annotated[Path, typer.Option(help="Agent system prompt file.")] = Path(
        "agent_system_prompt.txt"
    ),
    db: Annotated[Path, typer.Option(help="SQLite file with results.")] = DEFAULT_DB,
    resume: Annotated[int | None, typer.Option(help="Continue a run by its id.")] = None,
    mock: Annotated[bool, typer.Option(help="Use a fake agent (no GPU, for trying out).")] = False,
) -> None:
    """Give the agent every task, let it use simulated tools, and save everything it did."""
    target = explicit_target(model, None, base_url, api_key_env, mock)
    run_id = _execute_agent_run(
        lambda: _agent_target_provider(target, mock, on_wait=_wait_notice),
        scenarios,
        system_prompt,
        repeats,
        limit,
        max_steps,
        db,
        resume,
    )
    typer.echo(f"Next: vespera check {run_id}, then vespera report {run_id}")


def _execute_agent_run(
    make_provider: Callable[[], AgentProvider],
    scenarios: Path,
    system_prompt: Path,
    repeats: int,
    limit: int | None,
    max_steps: int,
    db: Path,
    resume: int | None,
    only_failed: int | None = None,
    details: bool = True,
) -> int:
    """Same as _execute_run, for an agent that uses simulated tools. Returns the run id."""
    progress = _print_progress if details else _ShortProgress()
    if isinstance(progress, _ShortProgress):
        _SHOWN.append(progress)
    try:
        run_id, summary = execute_agent_run(
            make_provider, scenarios, system_prompt, repeats, limit, max_steps, db, resume,
            on_start=_print_start, on_progress=progress, only_failed=only_failed,
        )
    finally:
        if isinstance(progress, _ShortProgress):
            progress.close()
            _SHOWN.remove(progress)
    return _print_saved(run_id, summary, db)
