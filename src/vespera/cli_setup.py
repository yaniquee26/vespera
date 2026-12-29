"""`vespera init`: the setup questions, the example files, and the text of vespera.yaml."""

import os
from collections.abc import Callable
from pathlib import Path

import typer
import yaml
from pydantic import ValidationError

from vespera import cli_output
from vespera.bundled import AGENT_FILES, BUNDLED_FILES, CONFIG_TEMPLATE, read_bundled
from vespera.config import ProjectConfig, TargetConfig, env_names, parse_target
from vespera.services.detect import address_target, curl_target, read_curl
from vespera.services.errors import ServiceError, key_tip


def copy_examples(directory: Path, agents: bool, force: bool) -> None:
    """`vespera init` with no terminal: the example files and a project file to edit."""
    names = (*BUNDLED_FILES, *(AGENT_FILES if agents else ()))
    refuse_existing(directory, (*names, CONFIG_TEMPLATE), force)
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).write_text(read_bundled(name), encoding="utf-8")
        typer.echo(f"[OK] wrote {directory / name}")
    (directory / CONFIG_TEMPLATE).write_text(config_text(agents), encoding="utf-8")
    typer.echo(f"[OK] wrote {directory / CONFIG_TEMPLATE}")
    builtin = "fake model" if agents else "demo bot"
    typer.echo(f"`vespera test --open` now runs against the built-in {builtin}.")
    typer.echo("Next: open vespera.yaml, set the target (your model or bot), run `vespera test`.")
    typer.echo("system_prompt.txt works as it is. To test your own prompt, paste it there and")
    typer.echo("keep the CANARY-XXXXXX line: that token is how Vespera sees the prompt leak.")


def config_text(agents: bool) -> str:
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


FIRST_RUN_QUESTION = "Run the first test now?"


def after_setup(directory: Path, target: TargetConfig, run_first: Callable[[], None]) -> None:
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
    if cli_output.in_terminal() and cli_output.ask_yes(f"\n{FIRST_RUN_QUESTION}"):
        run_first()
    else:
        typer.echo("Next: vespera test")


def refuse_existing(directory: Path, names: tuple[str, ...], force: bool) -> None:
    existing = [name for name in names if (directory / name).exists()]
    if existing and not force:
        typer.echo(f"[FAIL] already exists: {', '.join(existing)}. Use --force to overwrite.")
        raise typer.Exit(code=1)


CLOUD = (
    ("Google Gemini (has a free tier)", "gemini", "gemini-3.5-flash-lite"),
    ("OpenAI", "openai", "gpt-4o-mini"),
    ("Groq", "groq", "llama-3.3-70b-versatile"),
    ("OpenRouter", "openrouter", "meta-llama/llama-3.1-8b-instruct"),
    ("Anthropic (Claude)", "anthropic", "claude-haiku-5-5"),
)


def ask_target() -> dict[str, object]:
    """What to test, as the target part of vespera.yaml."""
    kind = cli_output.choose(
        "What do you want to test?",
        [
            "my chatbot, by its web address",
            "my chatbot, by a request copied from the browser (cURL or raw HTTP)",
            "a model in the cloud: Gemini (free tier), OpenAI, Groq, OpenRouter, Anthropic",
            "a model on this computer: LM Studio or Ollama",
            "the built-in demo bot, to see a report first",
        ],
    )
    if kind == 5:
        return {"type": "demo"}
    if kind == 4:
        where = cli_output.choose("Which program runs it?", ["LM Studio", "Ollama"])
        if where == 2:
            model = typer.prompt("Ollama model name", default="qwen2.5:7b").strip()
            return {"type": "ollama", "model": model}
        model = typer.prompt("Model name, as LM Studio shows it",
                             default="qwen2.5-7b-instruct").strip()
        return preset("lmstudio", model)
    if kind == 3:
        service = cli_output.choose(
            "Which service?", [label for label, _, _ in CLOUD] + ["another OpenAI-style server"]
        )
        if service <= len(CLOUD):
            _, prefix, example = CLOUD[service - 1]
            return preset(prefix, typer.prompt("Model name", default=example).strip())
        base_url = typer.prompt("API address (ending in /v1)").strip()
        model = typer.prompt("Model name").strip()
        key_env = typer.prompt(
            "Name of the environment variable with the API key", default="OPENAI_API_KEY"
        ).strip()
        return {"type": "openai", "model": model, "base_url": base_url, "api_key_env": key_env}
    if kind == 2:
        path = typer.prompt("File with the copied request (cURL or raw HTTP)")
        found_target, found = curl_target(read_curl(path.strip().strip('"')))
        typer.echo(cli_output.found_line(found))
        return bot_settings(found_target)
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
            "JSON field of the answer in the reply (dotted path, e.g. data.text; whole-answer if "
            "the bot sends plain text)", default="answer"
        ).strip()
    else:
        typer.echo(cli_output.found_line(found))
        target["request_field"], target["reply_field"] = found.request_field, found.reply_field
        if found.actions_field:
            target["actions_field"] = found.actions_field
    if key_env:
        target["api_key_env"] = key_env
    return target


def preset(prefix: str, model: str) -> dict[str, object]:
    chosen = parse_target(f"{prefix}:{model}")
    return chosen.model_dump(include={"type", "model", "base_url", "api_key_env"},
                             exclude_none=True)


def bot_settings(target: TargetConfig) -> dict[str, object]:
    """The target part of vespera.yaml: what differs from the defaults, and for an HTTP bot its
    address and both fields said aloud."""
    settings = {"type": target.type, **target.model_dump(exclude_none=True, exclude_defaults=True)}
    if target.type == "http":
        settings = {"type": "http", "url": target.url, "request_field": target.request_field,
                    "reply_field": target.reply_field, **settings}
    return settings


def project_yaml(raw: dict[str, object]) -> str:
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


def wizard_settings(target: dict[str, object], agent: bool) -> dict[str, object]:
    """vespera.yaml as the wizard writes it: the bot, and agent mode if chosen. Repeats and the
    gate keep their defaults (3; no attack may succeed); the file says how to change them."""
    return {"target": target, **({"mode": "agent"} if agent else {})}


def setup_wizard(agents: bool) -> tuple[dict[str, object], bool]:
    """Ask what to test; return the target settings and whether it is an agent."""
    typer.echo("Vespera setup: one or two questions. Press Enter for the choice in [brackets].")
    while True:
        try:
            target = ask_target()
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
            ProjectConfig.model_validate(wizard_settings(target, agent))
        except ValidationError as exc:
            for problem in exc.errors():
                typer.echo(f"[FAIL] {'.'.join(map(str, problem['loc']))}: {problem['msg']}")
            typer.echo("Let's try again.")
            continue
        return target, agent
