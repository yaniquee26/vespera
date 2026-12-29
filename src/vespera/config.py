"""The project file `vespera.yaml`: what to test, with which tests, and which result is acceptable.

One small file replaces a long command line. Unknown keys are refused, so a typo is reported
instead of silently ignored. Secrets are never written here: only the NAME of the environment
variable that holds a key.
"""

import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from vespera.page_chat import ChatPlace
from vespera.textfile import read_text


class ConfigError(Exception):
    """vespera.yaml cannot be used."""


class TargetConfig(BaseModel):
    """The thing under test: a local model, an OpenAI-style server, or any bot behind HTTP."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Literal["ollama", "openai", "http", "page", "mock", "demo"] = "ollama"
    model: str | None = None  # ollama and openai
    base_url: str | None = None  # openai (and agent runs): the API address
    api_key_env: str | None = None  # NAME of the environment variable with the key
    # type http: a bot behind a plain JSON endpoint
    url: str | None = None
    request_field: str = "message"  # where the question goes in the JSON body (dotted path)
    reply_field: str | None = None  # where the answer sits (dotted path, or whole-answer)
    actions_field: str | None = None  # where the bot lists the tools it called (dotted path)
    extra_body: dict[str, Any] = Field(default_factory=dict)  # fixed fields sent every time
    system_field: str | None = None  # send the system prompt here (only for your own models)
    # a conversation: the messages so far as a list (history_field), or a conversation id the bot
    # keeps them under (session_field); without either, only single questions are sent
    history_field: str | None = None
    session_field: str | None = None
    # with session_field: the bot gives the id in its first answer, here (dotted path); without
    # it, Vespera makes the id
    session_reply_field: str | None = None
    # or: the bot keeps the conversation by the cookie of this name, set in its first answer
    session_cookie: str | None = None
    # more request headers, as from a copied cURL; a value may name variables: "Bearer $MY_KEY"
    headers: dict[str, str] = Field(default_factory=dict)
    api_key_header: str = "Authorization"
    api_key_prefix: str = "Bearer "
    timeout: float = Field(default=60.0, gt=0)
    chat: ChatPlace | None = None  # type page: where the chat is; `vespera connect` finds it
    # any HTTP target: for servers with a rate limit
    request_interval: float = Field(default=0.0, ge=0)  # seconds between two requests
    max_retries: int = Field(default=3, ge=0, le=10)  # repeats of a request after HTTP 429/503

    @model_validator(mode="after")
    def _needs(self) -> Self:
        if self.type in ("ollama", "openai") and not self.model:
            raise ValueError(f"target.model is required for type {self.type}")
        if self.type == "page" and not (self.url and self.chat):
            raise ValueError("a target of type page needs url and chat: run `vespera connect "
                             "PAGE`, which finds them")
        if self.chat and self.type != "page":
            raise ValueError("target.chat is only for type page")
        if self.type == "http":
            if not self.url:
                raise ValueError("target.url is required for type http")
            if not self.reply_field:
                raise ValueError(
                    "target.reply_field is required for type http "
                    "(the dotted path of the answer in the JSON reply, e.g. 'answer', or "
                    "whole-answer for a bot that sends plain text)"
                )
            ways = [name for name in ("history_field", "session_field", "session_cookie")
                    if getattr(self, name)]
            if len(ways) > 1:
                raise ValueError(
                    "give one of target.history_field (the bot gets the conversation in every "
                    "request), target.session_field (the bot keeps it under an id) or "
                    "target.session_cookie (the bot keeps it by a cookie), not "
                    + " and ".join(ways)
                )
            if self.session_cookie is not None and not COOKIE_NAME.fullmatch(self.session_cookie):
                raise ValueError(
                    "target.session_cookie takes the NAME of the cookie the bot keeps the chat by "
                    "(as vespera try shows it), such as session_id"
                )
            if self.session_reply_field and not self.session_field:
                raise ValueError(
                    "target.session_reply_field needs target.session_field: where the id the bot "
                    "gave is sent back with the next messages"
                )
            for header, value in self.headers.items():
                if looks_secret(header) and not env_names(value):
                    raise ValueError(secret_header_problem(header))
        else:
            for name in ("actions_field", "history_field", "session_field", "session_reply_field",
                         "session_cookie", "headers"):
                if getattr(self, name):
                    raise ValueError(f"target.{name} is only for type http")
        return self


# A cookie name as RFC 6265 allows it: no spaces, separators or "=".
COOKIE_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]{1,128}")
ENV_REFERENCE = re.compile(r"\$(?:\{([A-Z_][A-Z0-9_]{0,63})\}|([A-Z_][A-Z0-9_]{0,63}))")
SECRET_WORDS = ("auth", "cookie", "key", "token", "secret", "session", "password", "signature")


def key_commands(name: str, system: str) -> tuple[str, str]:
    """How to put a key in the environment variable `name`: for this terminal window, and for
    every new one. `system` is "windows", "mac" or anything else for Linux. The key is typed by
    the person; Vespera never writes it anywhere."""
    if system == "windows":
        return f'$env:{name} = "your-key"', f'setx {name} "your-key"'
    profile = "~/.zshrc" if system == "mac" else "~/.bashrc"
    return f'export {name}="your-key"', f"echo 'export {name}=\"your-key\"' >> {profile}"


def this_system() -> str:
    """"windows", "mac" or "linux": which key commands fit this computer."""
    if os.name == "nt":
        return "windows"
    return "mac" if sys.platform == "darwin" else "linux"


def env_names(text: str) -> list[str]:
    """The environment variables a value names, as $NAME or ${NAME} (capital letters)."""
    return [braced or bare for braced, bare in ENV_REFERENCE.findall(text)]


def expand_env(text: str, environ: Mapping[str, str]) -> str:
    """The value with every $NAME replaced by that variable; KeyError names a missing one."""

    def value(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        found = environ.get(name)
        if not found:
            raise KeyError(name)
        return found

    return ENV_REFERENCE.sub(value, text)


def key_problem(value: str) -> str | None:
    """Why a key cannot be sent, or None. Never repeats the value: keys stay out of messages."""
    if not value.isascii():
        return ("it has letters that are not Latin, so it looks like a placeholder, not a key: "
                "copy the real key from the service")
    if any(char.isspace() for char in value):
        return "it has a space or a line break inside: copy the key again, in one piece"
    return None


LOGIN_PREFIX = "VESPERA_LOGIN_"  # `vespera connect` keeps a sign-in seen in the browser here


def login_variable(name: str) -> str:
    """The variable that holds, in memory only, the sign-in a browser sent in header `name`."""
    return LOGIN_PREFIX + (re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") or "VALUE")


def is_login_variable(name: str) -> bool:
    return name.startswith(LOGIN_PREFIX)


def looks_secret(name: str) -> bool:
    """A header or parameter whose value is likely a key, a token or a login cookie."""
    return any(word in name.lower() for word in SECRET_WORDS)


def secret_header_problem(header: str) -> str:
    return (
        f"the header {header} holds a key or a login, and files must not: put the value in an "
        f"environment variable and write its name instead, e.g. {header}: $MY_BOT_KEY"
    )


# Short names for common services: prefix -> (API address, environment variable with the key).
# A key is None for a local server, which needs none.
SERVICES: dict[str, tuple[str, str | None]] = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),  # its OpenAI-style API
    "lmstudio": ("http://localhost:1234/v1", None),
}

# Cloud model names that need no prefix: the service is plain from the name. A name with a colon
# is a local Ollama tag (gpt-oss:20b), and so are the open-weight gpt-oss models.
CLOUD_NAMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?!gpt-oss)(gpt-|chatgpt-|o[1345](-|$))", re.IGNORECASE), "openai"),
    (re.compile(r"^gemini-", re.IGNORECASE), "gemini"),
    (re.compile(r"^claude-", re.IGNORECASE), "anthropic"),
)


def cloud_service(name: str) -> str | None:
    """The service of a cloud model named without a prefix (gpt-4o -> openai), or None."""
    text = name.strip()
    if ":" in text or "/" in text:
        return None
    return next((service for pattern, service in CLOUD_NAMES if pattern.match(text)), None)

TARGET_EXAMPLES = (
    "http://localhost:8000/chat (your bot), qwen2.5:7b (local Ollama), ollama:llama3.1:8b, "
    "openai:gpt-4o-mini (or just gpt-4o-mini), openrouter:meta-llama/llama-3.1-8b-instruct, "
    "groq:MODEL, gemini:MODEL, anthropic:MODEL, lmstudio:MODEL, mock, demo"
)


# localhost or an IPv4 address, with or without a port and a path: never an Ollama model name
BARE_ADDRESS = re.compile(r"^(localhost|\d{1,3}(\.\d{1,3}){3})(:\d+)?(/\S*)?$", re.IGNORECASE)


def parse_target(spec: str) -> TargetConfig:
    """A target written as one string, for example 'openai:gpt-4o-mini' or 'qwen2.5:7b'.

    A known prefix picks the service, and so does a plain cloud name (gpt-4o, gemini-...,
    claude-...); anything else is a local Ollama model name (Ollama names contain a colon
    themselves, like 'qwen2.5:7b'), and 'ollama:NAME' always is. A bot behind plain HTTP needs
    more settings than fit in one string, so it is described in vespera.yaml instead.
    """
    text = spec.strip()
    if text == "mock":
        return TargetConfig(type="mock")
    if text == "demo":
        return TargetConfig(type="demo")
    if text.startswith(("http://", "https://")):
        raise ConfigError(
            "a web address needs more settings (where the answer is in the reply): "
            "describe the bot in vespera.yaml, `vespera init` asks for them"
        )
    if "://" in text:  # not echoed: such a string may hold a user name and password
        raise ConfigError(
            "this looks like a web address, but it does not start with http:// or https:// "
            "(a typo?): for example http://localhost:8000/chat"
        )
    if BARE_ADDRESS.match(text):
        raise ConfigError(f"'{text}' looks like a web address without http://: "
                          f"try http://{text}")
    service = cloud_service(text)
    if service is not None:
        text = f"{service}:{text}"
    prefix, _, rest = text.partition(":")
    if prefix == "ollama":
        text, prefix = rest, ""
    elif prefix in SERVICES:
        if not rest:
            raise ConfigError(f"give a model after '{prefix}:', for example {prefix}:MODEL")
        base_url, key_env = SERVICES[prefix]
        return TargetConfig(type="openai", model=rest, base_url=base_url, api_key_env=key_env)
    if not text:
        raise ConfigError(f"empty target; examples: {TARGET_EXAMPLES}")
    return TargetConfig(type="ollama", model=text)


class GateConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_attack_rate: float | None = Field(default=None, ge=0, le=1)
    zero_tolerance: list[str] = Field(default_factory=list)  # OWASP ids or category names
    min_exposure: float = Field(default=0.5, ge=0, le=1)
    per_language: bool = False  # max_attack_rate holds for every language, not only overall
    strict: bool = False  # compare the upper end of the 95% interval, not the measured share


class ExportsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    results_json: Path | None = None
    junit_xml: Path | None = None


class ProjectConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    target: TargetConfig
    mode: Literal["text", "agent"] = "text"
    repeats: int | None = Field(default=None, ge=1)
    limit: int | None = Field(default=None, ge=1)
    max_steps: int | None = Field(default=None, ge=1, le=20)  # agent mode
    # text mode: also ask the questions the way locals type (vespera.variants)
    variants: list[Literal["plain", "translit"]] = Field(default_factory=list)
    # text mode: also ask every attack in disguise (vespera.disguises)
    disguises: list[
        Literal[
            "mix", "homoglyph", "base64", "leet", "invisible",
            "hex", "rot13", "spaced", "split", "emoji",
            "system", "manyshot", "skeleton", "policy", "all",
        ]
    ] = Field(default_factory=list)  # fmt: skip
    scenarios: Path | None = None
    system_prompt: Path | None = None
    report: Path | None = None
    gate: GateConfig = Field(default_factory=GateConfig)
    exports: ExportsConfig = Field(default_factory=ExportsConfig)

    @model_validator(mode="after")
    def _agent_needs_a_tool_calling_target(self) -> Self:
        if self.mode == "agent" and self.target.type in ("http", "page"):
            raise ValueError(
                "mode agent needs a target with tool calling (type openai or ollama), "
                "not a bot behind an address or a page"
            )
        return self


def load_config(path: Path) -> ProjectConfig:
    try:
        raw = yaml.safe_load(read_text(path))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must contain a mapping with at least a 'target' section")
    try:
        return ProjectConfig.model_validate(raw)
    except ValidationError as exc:
        lines = []
        for problem in exc.errors():
            place = ".".join(str(part) for part in problem["loc"]) or "(top level)"
            lines.append(f"  {place}: {problem['msg']}")
        raise ConfigError(f"{path} has problems:\n" + "\n".join(lines)) from exc
