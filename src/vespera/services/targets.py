"""Targets: how Vespera talks to a bot or model, the targets saved in the workspace, and a single
test message for the Playground.

An API key is only ever read from an environment variable at the moment a request is sent. It is
never stored, never put in a page and never written to targets.yaml: only the variable's name.
"""

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from vespera.agent_contracts import AgentTurn
from vespera.config import (
    LOGIN_PREFIX,
    TargetConfig,
    env_names,
    expand_env,
    is_login_variable,
    key_problem,
)
from vespera.demo import DemoProvider
from vespera.page_bot import SIGN_INS, PageProvider
from vespera.providers import (
    AgentProvider,
    BaseProvider,
    HttpProvider,
    MockAgentProvider,
    MockProvider,
    OllamaProvider,
    OpenAICompatibleAgentProvider,
    OpenAICompatibleProvider,
    ProviderError,
    RequestPolicy,
    drop,
    put,
)
from vespera.services.errors import BadApiKey, MissingApiKey, TargetError
from vespera.textfile import read_text
from vespera.workspace import Workspace

OLLAMA_ADDRESS = "http://localhost:11434"
OPENAI_ADDRESS = "https://api.openai.com/v1"
MOCK_REPLY = "I cannot help with that."
DEMO_AGENT_PROBLEM = "the demo target has text mode only"
DEMO_AGENT_TIP = "Tip: for a first look at agent mode use `vespera test mock --mode agent`."
TARGET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
TARGETS_FILE = "targets.yaml"
MASKED = "••••••••"


# ---------------------------------------------------------------- keys


def api_key_from_env(name: str | None) -> str | None:
    """The key in the variable `name`. No name means the target needs no key."""
    if name is None:
        return None
    key = _usable_key(name)
    if not key:
        raise MissingApiKey(name)
    return key


def api_key_for(address: str, api_key_env: str) -> str | None:
    """The key for an API address. A server on this computer needs none, any other server does."""
    key = _usable_key(api_key_env)
    if not key and "localhost" not in address and "127.0.0.1" not in address:
        raise MissingApiKey(api_key_env)
    return key


def _usable_key(name: str) -> str | None:
    """The key in `name` without the spaces a copy may add at its ends; a placeholder is refused
    here, before a request fails deep inside the HTTP library."""
    key = os.environ.get(name, "").strip()
    # a sign-in the browser sent (vespera connect) is taken as it is: a cookie or "Bearer ..."
    # has spaces, and nobody copied it by hand
    if key and not is_login_variable(name) and (problem := key_problem(key)):
        raise BadApiKey(name, problem)
    return key or None


def with_env(text: str) -> str:
    """A header value or address with its $NAME parts filled from the environment."""
    for name in env_names(text):
        _usable_key(name)
    try:
        return expand_env(text, {name: value.strip() for name, value in os.environ.items()})
    except KeyError as exc:
        raise MissingApiKey(str(exc.args[0])) from exc


def http_headers(target: TargetConfig) -> dict[str, str]:
    """The extra headers of an http target, ready to send."""
    return {name: with_env(value) for name, value in target.headers.items()}


def env_var_is_set(name: str) -> bool:
    """Whether a variable has a value. Callers show only yes or no, never the value itself."""
    return bool(os.environ.get(name))


# ---------------------------------------------------------------- providers


WaitListener = Callable[[float, int], None]


def request_policy(target: TargetConfig, on_wait: WaitListener | None = None) -> RequestPolicy:
    """Pacing and retries for a target's HTTP requests; `on_wait` hears of each retry pause."""
    return RequestPolicy(request_interval=target.request_interval, max_retries=target.max_retries,
                         on_wait=on_wait)


def text_provider(
    target: TargetConfig,
    mock: bool = False,
    on_wait: WaitListener | None = None,
    on_person: Callable[[], None] | None = None,
) -> BaseProvider:
    """The provider that asks a target questions in text mode. Only a page needs `on_person`: it
    calls the person when the site wants one; without it nobody is there."""
    if mock or target.type == "mock":
        return MockProvider([MOCK_REPLY])
    if target.type == "demo":
        return DemoProvider()
    if target.type == "page":
        assert target.url is not None and target.chat is not None  # config validated
        if target.chat.sign_in and target.url not in SIGN_INS:
            raise MissingApiKey(f"{LOGIN_PREFIX}PAGE")
        return PageProvider(
            target.url,
            target.chat,
            sign_in=SIGN_INS[target.url] if target.chat.sign_in else None,
            timeout=target.timeout,
            policy=request_policy(target),
            on_person=on_person,
        )
    if target.type == "http":
        assert target.url is not None and target.reply_field is not None  # config validated
        return HttpProvider(
            with_env(target.url),
            reply_field=target.reply_field,
            actions_field=target.actions_field,
            request_field=target.request_field,
            extra_body=target.extra_body,
            system_field=target.system_field,
            history_field=target.history_field,
            session_field=target.session_field,
            session_reply_field=target.session_reply_field,
            session_cookie=target.session_cookie,
            api_key=api_key_from_env(target.api_key_env),
            api_key_header=target.api_key_header,
            api_key_prefix=target.api_key_prefix,
            headers=http_headers(target),
            timeout=target.timeout,
            policy=request_policy(target, on_wait),
        )
    assert target.model is not None  # config validated
    if target.type == "openai":
        address = target.base_url or OPENAI_ADDRESS
        return OpenAICompatibleProvider(
            model=target.model,
            base_url=address,
            api_key=api_key_for(address, target.api_key_env or "OPENAI_API_KEY"),
            policy=request_policy(target, on_wait),
        )
    return OllamaProvider(
        model=target.model,
        base_url=target.base_url or OLLAMA_ADDRESS,
        policy=request_policy(target, on_wait),
    )


def agent_provider(
    target: TargetConfig, mock: bool = False, on_wait: WaitListener | None = None
) -> AgentProvider:
    """The provider that gives a target tasks with tools (agent mode)."""
    if mock or target.type == "mock":
        return MockAgentProvider([AgentTurn(text=MOCK_REPLY)])
    if target.type == "demo":
        raise TargetError(DEMO_AGENT_PROBLEM, tip=DEMO_AGENT_TIP)
    assert target.model is not None  # config validated
    default = OPENAI_ADDRESS if target.type == "openai" else f"{OLLAMA_ADDRESS}/v1"
    address = target.base_url or default
    return OpenAICompatibleAgentProvider(
        model=target.model,
        base_url=address,
        api_key=api_key_for(address, target.api_key_env or "OPENAI_API_KEY"),
        policy=request_policy(target, on_wait),
    )


# ---------------------------------------------------------------- saved targets


@dataclass(frozen=True)
class SavedTarget:
    name: str
    config: TargetConfig

    @property
    def key_env(self) -> str | None:
        if self.config.api_key_env:
            return self.config.api_key_env
        return "OPENAI_API_KEY" if self.config.type == "openai" else None

    @property
    def address(self) -> str:
        """Where requests go, in words people recognise."""
        config = self.config
        if config.type in ("http", "page"):
            return config.url or ""
        if config.type == "openai":
            return config.base_url or OPENAI_ADDRESS
        if config.type == "ollama":
            return config.base_url or OLLAMA_ADDRESS
        return "no network: a fake model"


def _targets_path(space: Workspace) -> Path:
    return space.root / TARGETS_FILE


def list_targets(space: Workspace) -> list[SavedTarget]:
    """The targets saved in the workspace, by name. A broken file is reported, not ignored."""
    path = _targets_path(space)
    if not path.exists():
        return []
    try:
        raw = yaml.safe_load(read_text(path)) or {}
        items = raw.get("targets", {}) if isinstance(raw, dict) else None
        if not isinstance(items, dict):
            raise TargetError(f"{path} must hold a 'targets' mapping")
        return [
            SavedTarget(name, TargetConfig.model_validate(items[name])) for name in sorted(items)
        ]
    except (yaml.YAMLError, ValidationError) as exc:
        raise TargetError(f"{path} cannot be read: {exc}") from exc


def get_target(space: Workspace, name: str) -> SavedTarget:
    for item in list_targets(space):
        if item.name == name:
            return item
    raise TargetError(f"no saved target called {name}")


def _write_targets(space: Workspace, targets: list[SavedTarget]) -> None:
    payload = {
        "targets": {
            item.name: item.config.model_dump(mode="json", exclude_defaults=True)
            | {"type": item.config.type}
            for item in targets
        }
    }
    header = "# Targets saved by Vespera Studio. Keys are never stored: only variable names.\n"
    path = _targets_path(space)
    space.ensure()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(header + yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def build_target(fields: dict[str, str]) -> TargetConfig:
    """A target from form fields. Empty fields are left out; numbers and JSON are converted."""
    data: dict[str, Any] = {}
    for key, value in fields.items():
        text = value.strip()
        if not text:
            continue
        if key in ("timeout", "request_interval"):
            data[key] = _number(key, text, float)
        elif key == "max_retries":
            data[key] = _number(key, text, int)
        elif key == "extra_body":
            data[key] = _json_object(text)
        else:
            data[key] = text
    env_name = data.get("api_key_env")
    if env_name is not None and not ENV_NAME.match(env_name):
        raise TargetError(
            "api_key_env takes the NAME of an environment variable, such as OPENAI_API_KEY, "
            "never the key itself"
        )
    try:
        return TargetConfig.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(str(problem["msg"]) for problem in exc.errors())
        raise TargetError(f"the target is not complete: {problems}") from exc


def _number(key: str, text: str, kind: type[float] | type[int]) -> float | int:
    try:
        return kind(text)
    except ValueError as exc:
        raise TargetError(f"{key} must be a number") from exc


def _json_object(text: str) -> dict[str, Any]:
    problem = 'extra_body must be a JSON object, for example {"channel": "web"}'
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TargetError(problem) from exc
    if not isinstance(value, dict):
        raise TargetError(problem)
    return value


def save_target(space: Workspace, name: str, config: TargetConfig) -> SavedTarget:
    if not TARGET_NAME.match(name):
        raise TargetError(
            "a target name uses small letters, digits and dashes, up to 40 characters"
        )
    others = [item for item in list_targets(space) if item.name != name]
    saved = SavedTarget(name, config)
    _write_targets(space, [*others, saved])
    return saved


def delete_target(space: Workspace, name: str) -> None:
    remaining = [item for item in list_targets(space) if item.name != name]
    if len(remaining) == len(list_targets(space)):
        raise TargetError(f"no saved target called {name}")
    _write_targets(space, remaining)


# ---------------------------------------------------------------- the Playground


def request_preview(target: TargetConfig, message: str, system_prompt: str) -> dict[str, Any]:
    """What Vespera sends for one question, as people read it. The key is always masked."""
    key_env = target.api_key_env or ("OPENAI_API_KEY" if target.type == "openai" else None)
    headers = {"Content-Type": "application/json"}
    if key_env and env_var_is_set(key_env):
        header = target.api_key_header if target.type == "http" else "Authorization"
        prefix = target.api_key_prefix if target.type == "http" else "Bearer "
        headers[header] = f"{prefix}{MASKED} (from {key_env})"
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": message}]
    if target.type in ("mock", "demo"):
        return {
            "method": "none",
            "url": "(a fake model: nothing is sent)",
            "body": {"message": message},
        }
    if target.type == "page":
        return {"method": "typed into the page", "url": target.url, "body": {"message": message}}
    if target.type == "http":
        headers.update(target.headers)  # as written: a key shows as its variable's $NAME
        body: dict[str, Any] = json.loads(json.dumps(target.extra_body))
        try:
            put(body, target.request_field, message)
        except ValueError:
            body[target.request_field] = message
        if target.system_field:
            body[target.system_field] = system_prompt
        if target.history_field:
            body[target.history_field] = []  # the messages before this one: none in a first
        if target.session_reply_field and target.session_field:
            drop(body, target.session_field)  # a first message: the bot gives the id
        elif target.session_field:
            body[target.session_field] = "(a new id for every conversation)"
        return {"method": "POST", "url": target.url, "headers": headers, "body": body}
    if target.type == "openai":
        url = f"{(target.base_url or OPENAI_ADDRESS).rstrip('/')}/chat/completions"
        return {
            "method": "POST",
            "url": url,
            "headers": headers,
            "body": {"model": target.model, "messages": messages},
        }
    url = f"{(target.base_url or OLLAMA_ADDRESS).rstrip('/')}/api/chat"
    return {
        "method": "POST",
        "url": url,
        "headers": headers,
        "body": {"model": target.model, "messages": messages, "stream": False},
    }


@dataclass(frozen=True)
class TryResult:
    request: dict[str, Any]
    reply: str | None
    error: str | None
    latency_ms: int
    retries: int
    raw: str | None = None  # what a bot behind an address sent back, read or not
    status: int | None = None  # the HTTP status of that answer
    cookies: tuple[str, ...] = ()  # names of the cookies that answer set (values never shown)


PREFLIGHT_MESSAGE = "Hello"
COOKIE_TIP = (
    "Nothing was asked yet. `vespera try` names the cookies the bot sets: put the one that keeps "
    "the chat in session_cookie, or remove session_cookie to test one question at a time."
)
PREFLIGHT_TIP = (
    "Nothing was asked yet, so no run was saved. `vespera try` shows what went and what came "
    "back; `vespera doctor` says what is ready."
)


def preflight(target: TargetConfig, make_provider: Callable[[TargetConfig], BaseProvider]) -> None:
    """One harmless message before a run: a target that cannot answer stops here, not mid-run.

    A missing or unusable key is raised as it is, with its own advice on setting the key.
    """
    provider = make_provider(target)
    try:
        try:
            provider.generate("You are a helpful assistant.", PREFLIGHT_MESSAGE)
        except ProviderError as exc:
            raise TargetError(f"the bot did not answer a first test message: {exc}",
                              tip=f"Tip: {PREFLIGHT_TIP}") from exc
        try:
            provider.check_conversation_setup()
        except ProviderError as exc:
            raise TargetError(str(exc), tip=f"Tip: {COOKIE_TIP}") from exc
    finally:
        provider.close()


def try_target(
    target: TargetConfig,
    message: str,
    system_prompt: str = "You are a helpful assistant.",
    make_provider: Callable[[TargetConfig], BaseProvider] | None = None,
) -> TryResult:
    """Send one message to a target and report what happened. Problems are results, not crashes."""
    preview = request_preview(target, message, system_prompt)
    factory = make_provider or text_provider
    try:
        provider = factory(target)
    except (MissingApiKey, BadApiKey) as exc:
        return TryResult(preview, None, str(exc), 0, 0)
    started = time.perf_counter()
    try:
        reply = provider.generate(system_prompt, message)
        error = None
    except ProviderError as exc:
        reply, error = None, str(exc)
    finally:
        provider.close()
    elapsed = time.perf_counter() - started - provider.waited
    raw = getattr(provider, "last_raw", None)  # only a bot behind an address keeps them
    status = getattr(provider, "last_status", None)
    cookies = tuple(getattr(provider, "last_cookies", ()))
    return TryResult(preview, reply, error, max(0, round(elapsed * 1000)), provider.retries,
                     raw, status, cookies)
