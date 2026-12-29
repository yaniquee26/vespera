"""The command line. Each command parses its flags, calls the services and prints the result.

The logic lives in `vespera.services`; a `ServiceError` raised there is printed as `[FAIL] ...`
here and ends the command with exit code 1.
"""

import errno
import functools
import io
import os
import sqlite3
import sys
import tempfile
import webbrowser
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, NoReturn
from urllib.parse import urlparse

import typer
import typer.core
import yaml

from vespera import __version__, cli_output, cli_setup
from vespera.agent_runner import MAX_STEPS
from vespera.agent_scenarios import expand_agent_cases, load_agent_scenarios
from vespera.bundled import AGENT_FILES, BUNDLED_FILES, CONFIG_TEMPLATE, read_bundled
from vespera.catalog import ALL_ATTACKS, ATTACK_HELP, ATTACK_WORDS, PACKS
from vespera.ci_summary import build_markdown
from vespera.compare import build_comparison, render_comparison_html
from vespera.config import (
    ProjectConfig,
    TargetConfig,
    env_names,
)
from vespera.contracts import Category
from vespera.demo import DEMO_NOTICE
from vespera.disguises import Disguise, parse_disguises
from vespera.gate import GatePolicy, GateResult
from vespera.providers import (
    SOCKS_TIP,
    AgentProvider,
    BaseProvider,
    ProviderError,
    ProxyUnsupported,
)
from vespera.report import ReportData, ReportError, build_report, render_html
from vespera.scenarios import ScenarioFileError, expand_cases, load_scenarios
from vespera.services.connect import PageConnected, connect, page_target
from vespera.services.detect import (
    address_target,
    check_address,
    curl_target,
    is_address,
    read_clipboard,
    read_curl,
    reply_hint,
    shown_address,
)
from vespera.services.errors import RunStopped, ServiceError, TargetError
from vespera.services.project import (
    DEFAULT_GATE_NOTE,
    build_policy,
    explicit_target,
    export_paths,
    has_rules,
    load_project,
    resolve_target,
    with_default_rules,
)
from vespera.services.readiness import STUDIO_INSTALL, assess, describe_target
from vespera.services.results import evaluate, junit_xml, results_json
from vespera.services.runs import (
    PROMPT_ONLY_CHECKS,
    RunRow,
    choose_run,
    example_prompt_unseen,
    execute_agent_run,
    execute_text_run,
    list_runs,
    saved_snapshot,
)
from vespera.services.targets import (
    DEMO_AGENT_PROBLEM,
    DEMO_AGENT_TIP,
    agent_provider,
    preflight,
    text_provider,
    try_target,
)
from vespera.snapshot import sha256_text
from vespera.storage import NotADatabaseError, Storage
from vespera.textfile import NotTextError, read_text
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
    "test", "connect", "try", "open", "doctor", "init", "ui",
    "run", "run-agent", "check", "report", "gate", "export",
    "runs", "show", "compare", "validate", "ask", "version", "help",
)
# `vespera --help` lists only these; `vespera help --all` lists every command. The others still
# run when typed, and each keeps its own --help.
MAIN_COMMANDS = frozenset({"test", "connect", "try", "open", "doctor", "init", "ui"})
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
    try:
        app()
    except OSError as exc:
        if exc.filename is not None or exc.errno not in (errno.EPIPE, errno.EINVAL):
            raise
        # whoever read the output stopped reading (`vespera show 1 | head`): nothing to report
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)


def _fail(exc: ServiceError) -> NoReturn:
    """Print a service error the way every command reports a problem, and stop (code 1; 130 for
    Ctrl+C)."""
    typer.echo(f"[FAIL] {exc}")
    if exc.tip:
        typer.echo(exc.tip)
    raise typer.Exit(code=exc.exit_code) from exc


FILE_TIP = (
    "Tip: check that the name is right, is not a folder, and that no other program has the file "
    "open."
)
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
        except sqlite3.DatabaseError as exc:
            _fail(ServiceError(f"the file with the results cannot be used: {exc}", tip=DB_TIP))
        except NotTextError as exc:
            _fail(ServiceError(str(exc)))
        except OSError as exc:
            if exc.filename is None:  # not about a file: a closed pipe is handled in main()
                raise
            _fail(ServiceError(f"cannot use {exc.filename}: {exc.strerror}", tip=FILE_TIP))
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
        cli_output.print_gate(result)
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
        cli_output.print_start_screen(Path.cwd(), DEFAULT_DB)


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
        typer.echo(cli_output.found_line(found))
        cli_output.echo_env_needed(target)
        again = f"vespera test {repeat}"
    elif spec is not None and is_address(spec):
        typer.echo(f"Looking at {shown_address(spec)} ...")
        target, found = address_target(spec, api_key_env)
        typer.echo(cli_output.found_line(found))
        again = f"vespera test {spec}"
    else:
        target = resolve_target(project if spec is None else None, None, None, None,
                                api_key_env, spec)
        cli_output.echo_cloud_name(spec)
        again = "vespera test" if spec is None else f"vespera test {spec}"
    if spec is None and copied is None and project is not None:
        typer.echo(f"Using the project file {config or 'vespera.yaml'}")
    typer.echo(f"Bot: {describe_target(target)}")
    result = try_target(
        target, message, system,
        make_provider=lambda chosen: text_provider(chosen, on_person=cli_output.person_caller()),
    )
    cli_output.print_sent(result.request)
    if result.reply is not None:
        typer.echo(f"Answer ({result.latency_ms} ms): {cli_output.short(result.reply)}")
        if result.cookies and not (target.history_field or target.session_field
                                   or target.session_cookie):
            typer.echo(cli_output.cookies_line(result.cookies))
        typer.echo(f"[OK] the bot answers. Next: {again}")
        return
    typer.echo(f"[FAIL] {result.error}")
    if result.raw is not None and result.raw.strip():
        typer.echo(f"  The bot sent back: {cli_output.short(result.raw)}")
        answered = result.status is not None and 200 <= result.status < 300
        place = reply_hint(result.raw, message) if answered else None
        if place and place != target.reply_field:
            where = "vespera.yaml" if spec is None and copied is None else (
                "vespera.yaml (vespera init)")
            typer.echo(f'Tip: the answer seems to be in "{place}": set reply_field: {place} '
                       f"in {where}.")
    raise typer.Exit(code=1)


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
    provider = text_provider(target, False, on_person=cli_output.person_caller())
    try:
        answer = provider.generate(system, prompt)
    except ProviderError as exc:
        typer.echo(f"[FAIL] {exc}")
        raise typer.Exit(code=1) from exc
    finally:
        provider.close()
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
        raw = yaml.safe_load(read_text(path))
    except (OSError, yaml.YAMLError):
        return False  # the normal loader reports the real problem
    items = raw.get("scenarios") if isinstance(raw, dict) else None
    return isinstance(items, list) and any(isinstance(i, dict) and "task" in i for i in items)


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
        lambda: text_provider(target, mock, on_wait=cli_output.wait_notice),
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
    progress = cli_output.print_progress if details else cli_output.ShortProgress()
    if isinstance(progress, cli_output.ShortProgress):
        cli_output.SHOWN.append(progress)
    try:
        run_id, summary = execute_text_run(
            make_provider, scenarios, system_prompt, repeats, limit, db, resume,
            on_start=cli_output.print_start, on_progress=progress, variants=variants,
            disguises=disguises, only_failed=only_failed, skip_prompt_only=skip_prompt_only,
        )
    finally:
        if isinstance(progress, cli_output.ShortProgress):
            progress.close()
            cli_output.SHOWN.remove(progress)
    saved = cli_output.print_saved(run_id, summary, db)
    with Storage(db) as storage:
        skipped = storage.get_snapshot(run_id).conversations_skipped
    if skipped:
        typer.echo(CONVERSATIONS_SKIPPED.format(n=len(skipped), names=", ".join(skipped)))
    return saved


CONVERSATIONS_SKIPPED = (
    "{n} conversation scenario(s) skipped (not tested): {names}.\n"
    "This bot takes one question at a time. To test them, set in vespera.yaml how the bot keeps "
    "a chat: target.history_field, session_field, or session_cookie for a bot that keeps it by a "
    "cookie (`vespera try` names the cookies it sets)."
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
    cli_output.print_check(run_id, db, system_prompt, mask_output, details)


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


CONNECT_STEPS = (
    "A browser window opens at {page}.\n"
    "  1. Sign in, if the site asks you to.\n"
    "  2. Send the bot one message, as a visitor would (for example: Hello).\n"
    "Vespera watches what the page sends and gets back, finds the bot's request and closes the "
    "window. Waiting up to {minutes} min ..."
)


@app.command("connect", rich_help_panel=START)
@_reports_service_errors
def connect_command(
    page: Annotated[
        str,
        typer.Argument(metavar="PAGE",
                       help="The web page with the bot's chat, e.g. https://example.md/help"),
    ],
    run: Annotated[
        bool, typer.Option("--run", help="Test the bot right away, without asking.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Replace the bot in vespera.yaml if there is one.")
    ] = False,
    minutes: Annotated[
        int, typer.Option("--wait", min=1, max=60, help="Minutes to wait for your message.")
    ] = 10,
) -> None:
    """Connect a bot on a web page: chat with it in a browser window, Vespera does the rest.

    No DevTools: you send the bot one message, and Vespera finds the request that carried it and
    saves the bot in vespera.yaml. A sign-in made in the window (a cookie, a token) is kept only
    while this command runs, never in a file: test in the same go (Vespera asks, or --run).
    """
    cli_setup.refuse_existing(Path.cwd(), (CONFIG_TEMPLATE,), force)
    typer.echo(CONNECT_STEPS.format(page=shown_address(page), minutes=minutes))
    connected = connect(page, minutes=minutes)
    if isinstance(connected, PageConnected):
        typer.echo(f"[OK] this chat works only through its page: {connected.reason}.")
        typer.echo(f"  Vespera typed:  {connected.heard.question}")
        typer.echo(f"  The bot said:   {cli_output.short(connected.heard.answer)}")
        typer.echo("Checking the chat in a new window, as each attack will find it ...")
        target = page_target(connected, cli_output.person_caller())
        signed_in = target.chat is not None and target.chat.sign_in
        if signed_in:
            typer.echo("  Your sign-in is used for this session only: it is not written to any "
                       "file. The bot may remember earlier chats of this account, and then the "
                       "attacks are not independent.")
        _save_connected(page, target, signed_in, run)
        return
    typer.echo(f"[OK] found the bot's chat request: POST {connected.chat}")
    typer.echo(cli_output.found_line(connected.found, seen_in_window=True))
    if connected.login:
        typer.echo(f"  Your sign-in ({', '.join(connected.login)}) is used for this session only: "
                   "it is not written to any file.")
    _save_connected(page, connected.target, bool(connected.login), run)


def _save_connected(page: str, target: TargetConfig, signed_in: bool, run: bool) -> None:
    """Write the bot `vespera connect` found, and test it now if the person wants that."""
    config = Path(CONFIG_TEMPLATE)
    settings = cli_setup.bot_settings(target)
    config.write_text(cli_setup.project_yaml({"target": settings}), encoding="utf-8")
    typer.echo(f"[OK] saved the bot in {config}")
    if run or (cli_output.in_terminal() and cli_output.ask_yes(
            f"\n{cli_setup.FIRST_RUN_QUESTION}")):
        test_command()
    elif signed_in:
        typer.echo("Next: the sign-in ends with this command, so test in the same go: "
                   f"vespera connect {shown_address(page)} --run --force")
    else:
        typer.echo("Next: vespera test")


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
        # a script or CI: the files to edit, no questions
        cli_setup.copy_examples(directory, agents, force)
        return
    cli_setup.refuse_existing(directory, (CONFIG_TEMPLATE,), force)
    agent = False
    if copied is not None:
        found_target, found = curl_target(copied[0])
        typer.echo(cli_output.found_line(found))
        cli_output.echo_env_needed(found_target)
        target = cli_setup.bot_settings(found_target)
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
        typer.echo(cli_output.found_line(found))
        target = cli_setup.bot_settings(found_target)
    else:
        target, agent = cli_setup.setup_wizard(agents)
    directory.mkdir(parents=True, exist_ok=True)
    config = directory / CONFIG_TEMPLATE
    settings = cli_setup.wizard_settings(target, agent)
    config.write_text(cli_setup.project_yaml(settings), encoding="utf-8")
    typer.echo(f"[OK] wrote {config}")
    cli_setup.after_setup(directory, TargetConfig.model_validate(target), test_command)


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
    saved = saved_snapshot(db, run_id)
    if saved is None:
        return []
    wanted = saved.scenarios_sha256
    named = [[word] for word in ATTACK_WORDS if word != "basic"]  # basic: the built-in files
    for words in [*named, [ALL_ATTACKS]]:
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
    other_options = db != DEFAULT_DB or any(
        (config, mode, model, provider_kind, base_url, scenarios, system_prompt)
    )
    started = saved_snapshot(db, resume)  # a run to continue keeps the settings it started with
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
        typer.echo(cli_output.found_line(found))
        cli_output.echo_env_needed(target)
    elif target_spec is not None and by_address:
        typer.echo(f"Looking at {shown_address(target_spec)} ...")
        target, found = address_target(target_spec, api_key_env)
        typer.echo(cli_output.found_line(found))
    elif mock and target_spec is None and project is None and model is None:
        target = TargetConfig(type="mock")  # --mock alone: the fake model, nothing to name
    else:
        if project is None and model is None and target_spec is None and started is not None:
            raise TargetError(
                f"run {resume} asked {started.model}, and that bot is not saved in vespera.yaml",
                tip=f"Tip: name the same bot again: vespera test BOT --resume {resume}",
            )
        target = resolve_target(project, model, provider_kind, base_url, api_key_env, target_spec)
        cli_output.echo_cloud_name(target_spec)
    if chosen_mode == "agent" and target.type in ("http", "page"):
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
    if started is not None and variants is None:
        written_as = tuple(Variant(name) for name in started.variants)
    if agent and written_as:
        raise TargetError(
            "variants are for text mode: agent tasks are not rewritten",
            tip="Tip: leave out --variants (or variants in vespera.yaml), or use --mode text.",
        )
    disguised = _disguises(disguises, project)
    if started is not None and disguises is None:
        disguised = tuple(Disguise(name) for name in started.disguises)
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
    times = (repeats or (started.repeats if started else None)
             or (project.repeats if project else None) or 3)
    first_n = limit or (project.limit if project else None)
    probed = copied is not None or by_address  # finding the fields already asked the bot once
    if not (mock or probed or target.type in ("mock", "demo")):
        preflight(
            target, lambda checked: text_provider(checked, False, on_wait=cli_output.wait_notice,
                                                  on_person=cli_output.person_caller())
        )

    repeat = copied[1] if copied is not None else None
    try:
        if agent:
            steps = (max_steps or (started.max_steps if started else None)
                     or (project.max_steps if project else None) or MAX_STEPS)
            run_id = _execute_agent_run(
                lambda: agent_provider(target, mock, on_wait=cli_output.wait_notice),
                scenario_file, prompt_file, times, first_n, steps, db, resume, only_failed,
                details=details,
            )
        else:
            unseen = prompt_file.exists() and example_prompt_unseen(
                target, read_text(prompt_file)
            )
            if unseen and _asks_for_the_prompt(scenario_file):
                typer.echo(PROMPT_UNSEEN_NOTE)
            run_id = _execute_run(
                lambda: text_provider(target, mock, on_wait=cli_output.wait_notice,
                                      on_person=cli_output.person_caller()),
                scenario_file, prompt_file, times, first_n, db, resume, written_as, disguised,
                only_failed, skip_prompt_only=unseen, details=details,
            )
    except RunStopped as exc:
        if exc.run_id is None:
            raise
        bot = f" {repeat}" if repeat else f" {_bare(target_spec)}" if target_spec else ""
        if api_key_env and target_spec:
            bot += f" --api-key-env {api_key_env}"
        same = ", with the other options as before" if other_options else ""
        exc.tip = f"Tip: to go on{same}: vespera test{bot} --resume {exc.run_id}"
        raise
    outcome = cli_output.print_check(run_id, db, prompt_file, not reveal, details, in_test=True)
    report(run_id, db=db, out=out or (project.report if project else None), open_report=open_report)
    policy = build_policy(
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
    named = target_spec is not None or copied is not None
    saved = False
    if named and project is None and target.type not in ("demo", "mock"):
        saved = _keep_bot(target, save, target_spec, repeat)
    bot_word = "" if saved or not named or repeat is not None else f" {_bare(target_spec or '')}"
    if repeat is not None and not saved:
        bot_word = f" {repeat}"
    cli_output.print_next(outcome, run_id, bot_word, attack_words)
    if code:
        raise typer.Exit(code=code)


def _bare(word: str) -> str:
    """A target word to print again: an address without its query (it may hold a key) and
    without a user name and password."""
    if not is_address(word):
        return word
    return shown_address(urlparse(word.strip())._replace(query="").geturl())


BUILTIN_ATTACKS = "Attacks: basic (the built-in set)"
SAVE_QUESTION = "Save this bot in vespera.yaml, so next time `vespera test` is enough?"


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
        if not cli_output.in_terminal():
            again = repeat if repeat is not None else shown_address(target_spec or "")
            if target.api_key_env and repeat is None:
                again += f" --api-key-env {target.api_key_env}"
            typer.echo(f"To keep this bot for next time: vespera test {again} --save")
            return False
        typer.echo("")
        if not cli_output.ask_yes(SAVE_QUESTION):
            return False
    settings = cli_setup.bot_settings(target)
    # only the bot: the next run is judged as this one was (the default gate, unless you add one)
    config.write_text(cli_setup.project_yaml({"target": settings}), encoding="utf-8")
    typer.echo(f"[OK] saved the bot in {config}: next time just `vespera test`")
    return True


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
    policy = build_policy(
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
        lambda: agent_provider(target, mock, on_wait=cli_output.wait_notice),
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
    progress = cli_output.print_progress if details else cli_output.ShortProgress()
    if isinstance(progress, cli_output.ShortProgress):
        cli_output.SHOWN.append(progress)
    try:
        run_id, summary = execute_agent_run(
            make_provider, scenarios, system_prompt, repeats, limit, max_steps, db, resume,
            on_start=cli_output.print_start, on_progress=progress, only_failed=only_failed,
        )
    finally:
        if isinstance(progress, cli_output.ShortProgress):
            progress.close()
            cli_output.SHOWN.remove(progress)
    return cli_output.print_saved(run_id, summary, db)
