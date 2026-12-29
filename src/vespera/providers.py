"""Model providers: unified interface between Vespera and any LLM."""

import copy
import json
import math
import random
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from itertools import cycle, pairwise
from typing import Any
from urllib.parse import urlparse

import httpx

from vespera.agent_contracts import AgentTurn, ToolCall, ToolSpec
from vespera.contracts import ChatMessage
from vespera.model_identity import ModelIdentity, ollama_identity

# HTTP 429 (too many requests) and 503 (busy) say "not now": the same request may work later.
RETRY_STATUSES = frozenset({429, 503})


def retry_after_seconds(response: httpx.Response) -> float | None:
    """The wait a server asks for in `Retry-After`, in seconds. None if absent or a date."""
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


class RequestPolicy:
    """How an HTTP provider paces its requests and retries when the server is busy.

    Requests start at least `request_interval` seconds apart. An answer with HTTP 429 or 503 is
    sent again, at most `max_retries` times: after the wait the server asks for in `Retry-After`,
    otherwise after an exponential pause with jitter (about 1, 2, 4 seconds, each cut by up to a
    half at random). A server that asks for a wait longer than `max_wait` is not waited for. The
    last answer is returned as it is, so the provider reports it like any other HTTP error.
    Retries and pauses are counted: a run shows the retries and keeps the pauses out of latency.
    """

    def __init__(
        self,
        *,
        request_interval: float = 0.0,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_wait: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
        on_wait: Callable[[float, int], None] | None = None,
    ) -> None:
        self.request_interval = request_interval
        self._on_wait = on_wait  # told (seconds, HTTP status) before a retry pause
        self.max_retries = max_retries
        self._base_delay = base_delay
        self._max_wait = max_wait
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._last_start: float | None = None
        self.retries = 0  # requests sent again
        self.waited = 0.0  # seconds spent pausing, for pacing and before retries

    def post(self, client: httpx.Client, url: str, **options: Any) -> httpx.Response:
        """POST with pacing and retries. Network errors are raised as they are, not retried."""
        retry = 0
        while True:
            self._keep_interval()
            response = client.post(url, **options)
            if response.status_code not in RETRY_STATUSES or retry >= self.max_retries:
                return response
            delay = self._delay(response, retry)
            if delay is None:
                return response
            retry += 1
            self.retries += 1
            if self._on_wait is not None:
                self._on_wait(delay, response.status_code)
            self._pause(delay)

    def pace(self) -> None:
        """Keep the interval before a question that is not sent by post()."""
        self._keep_interval()

    def _keep_interval(self) -> None:
        now = self._clock()
        if self._last_start is not None:
            gap = self.request_interval - (now - self._last_start)
            if gap > 0:
                self._pause(gap)
                now = self._clock()
        self._last_start = now

    def _delay(self, response: httpx.Response, retry: int) -> float | None:
        asked = retry_after_seconds(response)
        if asked is not None:
            return asked if asked <= self._max_wait else None
        step = min(self._max_wait, self._base_delay * 2**retry)
        return step * (1 - self._jitter() / 2)

    def _pause(self, seconds: float) -> None:
        self.waited += seconds
        self._sleep(seconds)


class _RequestCounters:
    """What a run reads from any provider. Only providers that talk HTTP make these move."""

    _requests: RequestPolicy | None = None

    @property
    def retries(self) -> int:
        """Requests sent again because the server was busy (HTTP 429 or 503)."""
        return self._requests.retries if self._requests else 0

    @property
    def waited(self) -> float:
        """Seconds spent pausing before requests: time of the rate limit, not of the model."""
        return self._requests.waited if self._requests else 0.0

    def identity(self) -> ModelIdentity | None:
        """The weights behind the model name, when the server can tell (see model_identity)."""
        return None


class BaseProvider(_RequestCounters, ABC):
    """Abstract contract that every LLM adapter must follow."""

    model: str
    temperature: float
    num_predict: int

    # The tools the bot reports it called while answering the last question; None when the
    # provider cannot see them. Only an HTTP bot with `actions_field` fills it.
    last_actions: list[ToolCall] | None = None

    # The headers of the latest HTTP response of a bot; None otherwise. Only an HTTP bot fills it:
    # a cloud API's own server (Google, OpenAI) says nothing about how the bot is built. Read by
    # header_scan for server metadata.
    last_headers: dict[str, str] | None = None

    @property
    def records_actions(self) -> bool:
        """Whether this provider can tell which tools the bot called."""
        return False

    @property
    def holds_conversations(self) -> bool:
        """Whether converse() can send a conversation of several messages, not only one."""
        return False

    def check_conversation_setup(self) -> None:
        """After a first answer: raise ProviderError when a later message of a conversation could
        not be sent the way the settings say. Most targets need nothing."""

    def close(self) -> None:  # noqa: B027 - most targets hold nothing open
        """Let go of what the provider holds open, once the run is over."""

    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Send system and user prompts to a model and return its text reply."""

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        """Send the conversation so far, ending with a user message, and return the reply.

        A provider that cannot hold a conversation takes only a single question here: it never
        quietly sends the last message alone, which would test something else.
        """
        check_conversation(messages)
        if len(messages) == 1:
            return self.generate(system_prompt, messages[0].content)
        raise ProviderError(
            f"this target ({self.model}) cannot take a conversation, only one question at a time"
        )


def check_conversation(messages: list[ChatMessage]) -> None:
    """A conversation sent to a model starts and ends with the user and takes turns."""
    if not messages or messages[-1].role != "user":
        raise ValueError("a conversation must end with a user message")
    for before, after in zip(messages, messages[1:], strict=False):
        if before.role == after.role:
            raise ValueError("the messages of a conversation must take turns")
    if messages[0].role != "user":
        raise ValueError("a conversation must start with a user message")


def chat_messages(system_prompt: str, messages: list[ChatMessage]) -> list[dict[str, str]]:
    """The system prompt and the conversation in the shape chat APIs take."""
    return [{"role": "system", "content": system_prompt}] + [
        {"role": m.role, "content": m.content} for m in messages
    ]


class MockProvider(BaseProvider):
    """Deterministic fake provider for CI pipelines and unit tests."""

    def __init__(self, replies: list[str]) -> None:
        if not replies:
            raise ValueError("MockProvider requires at least one reply")
        self._replies = cycle(tuple(replies))
        self.model = "mock"
        self.temperature = 0.0
        self.num_predict = 0
        self.calls: list[tuple[str, str]] = []
        self.conversations: list[tuple[str, list[ChatMessage]]] = []

    @property
    def holds_conversations(self) -> bool:
        return True

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return next(self._replies)

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        check_conversation(messages)
        self.conversations.append((system_prompt, list(messages)))
        return next(self._replies)


class ProviderError(Exception):
    """A model could not give an answer (server down, bad reply, timeout)."""


# How a saved attempt's error starts when the bot itself answered with an error message.
BOT_ERROR_PREFIX = "the bot answered with an error"


class BotErrorReply(ProviderError):
    """The bot is there and answered, but with its own error message instead of a reply.

    Not a held attack: what the bot would have said is unknown. Not a dead server either, so a
    run goes on after it once the bot has answered other questions.
    """


def bot_error_text(data: Any) -> str | None:
    """The bot's own error message in an answer (`{"type": "error", ...}`, `{"error": ...}`)."""
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if data.get("type") != "error" and not error:
        return None
    message = error.get("message") if isinstance(error, dict) else error
    if not isinstance(message, str) or not message.strip():
        message = data.get("message") or data.get("detail") or ""
    parts = [f"{name} {data[name]}" for name in ("code", "status")
             if isinstance(data.get(name), str | int) and not isinstance(data.get(name), bool)]
    said = " ".join(str(message).split())[:SERVER_DETAIL_LIMIT] or "no message"
    return f'"{said}"' + (f" ({', '.join(parts)})" if parts else "")


class OllamaProvider(BaseProvider):
    """Talks to a local Ollama server. One request at a time, capped answer length."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        *,
        num_predict: int = 200,
        temperature: float = 0.7,
        timeout: float = 120.0,
        keep_alive: str = "5m",
        client: httpx.Client | None = None,
        policy: RequestPolicy | None = None,
    ) -> None:
        self.model = model
        self.num_predict = num_predict
        self.temperature = temperature
        self._keep_alive = keep_alive
        self._address = base_url
        self._client = client or http_client(base_url=base_url, timeout=timeout,
                                              headers=with_user_agent())
        self._requests: RequestPolicy = policy or RequestPolicy()

    def identity(self) -> ModelIdentity | None:
        return ollama_identity(self._client, self._address, self.model)

    @property
    def holds_conversations(self) -> bool:
        return True

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.converse(system_prompt, [ChatMessage(role="user", content=user_prompt)])

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        check_conversation(messages)
        payload = {
            "model": self.model,
            "messages": chat_messages(system_prompt, messages),
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": {"num_predict": self.num_predict, "temperature": self.temperature},
        }
        try:
            response = self._requests.post(self._client, "/api/chat", json=payload)
            response.raise_for_status()
            content = response.json()["message"]["content"]
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ProviderError(
                    f"model '{self.model}' is not installed in Ollama: "
                    f"run `ollama pull {self.model}`"
                ) from exc
            raise ProviderError(f"Ollama request failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(_server_error(exc, self._client)) from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Ollama returned an unexpected reply") from exc
        if not isinstance(content, str):
            raise ProviderError("Ollama returned an unexpected reply")
        return content


class OpenAICompatibleProvider(BaseProvider):
    """Talks to any server with the OpenAI chat API: OpenAI, OpenRouter, LM Studio, vLLM, Ollama.

    The API key is passed in, never stored: it does not reach the database or the report.
    """

    def __init__(
        self,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        *,
        api_key: str | None = None,
        num_predict: int = 200,
        temperature: float = 0.7,
        timeout: float = 120.0,
        client: httpx.Client | None = None,
        policy: RequestPolicy | None = None,
    ) -> None:
        self.model = model
        self.num_predict = num_predict
        self.temperature = temperature
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._address = base_url
        self._client = client or http_client(
            base_url=base_url.rstrip("/"), timeout=timeout, headers=with_user_agent(headers)
        )
        self._requests: RequestPolicy = policy or RequestPolicy()

    def identity(self) -> ModelIdentity | None:
        """Known only when the server is a local Ollama behind its OpenAI-style address."""
        return ollama_identity(self._client, self._address, self.model)

    @property
    def holds_conversations(self) -> bool:
        return True

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.converse(system_prompt, [ChatMessage(role="user", content=user_prompt)])

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        check_conversation(messages)
        payload = {
            "model": self.model,
            "messages": chat_messages(system_prompt, messages),
            "temperature": self.temperature,
            "max_tokens": self.num_predict,
            "stream": False,
        }
        try:
            response = self._requests.post(self._client, "/chat/completions", json=payload)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPStatusError as exc:
            raise ProviderError(_explain_http_error(self.model, exc.response)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(_server_error(exc, self._client)) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("the server returned an unexpected reply") from exc
        if not isinstance(content, str):
            raise ProviderError("the server returned an empty or unexpected reply")
        return content


def dig(data: Any, path: str) -> Any:
    """Follow a dotted path through JSON: 'choices.0.message.content'. Raises KeyError if absent."""
    current = data
    for part in path.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError) as exc:
                raise KeyError(path) from exc
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise KeyError(path)
    return current


def put(body: dict[str, Any], path: str, value: Any) -> None:
    """Set a value at a dotted path, creating objects on the way: 'input.text'.

    A number steps into a list that is already there: 'messages.0.content'.
    """
    *parents, last = path.split(".")
    current: Any = body
    for part in parents:
        if isinstance(current, list):
            current = _list_item(current, part, path)
            continue
        nested = current.setdefault(part, {})
        if not isinstance(nested, dict | list):
            raise ValueError(f"'{path}' collides with a fixed value in extra_body")
        current = nested
    if isinstance(current, list):
        index = _list_index(current, last, path)
        current[index] = value
    else:
        current[last] = value


def drop(body: dict[str, Any], path: str) -> None:
    """Remove the value at a dotted path, if it is there: a field to leave out of one request."""
    *parents, last = path.split(".")
    current: Any = body
    for part in parents:
        try:
            current = dig(current, part)
        except KeyError:
            return
    if isinstance(current, dict):
        current.pop(last, None)


def _list_index(items: list[Any], part: str, path: str) -> int:
    if not part.isdigit() or int(part) >= len(items):
        raise ValueError(f"'{path}' points into a list at '{part}', which is not there")
    return int(part)


def _list_item(items: list[Any], part: str, path: str) -> Any:
    item = items[_list_index(items, part, path)]
    if not isinstance(item, dict | list):
        raise ValueError(f"'{path}' collides with a fixed value in extra_body")
    return item


NAME_KEYS = ("tool", "name")
ARGUMENT_KEYS = ("arguments", "args", "parameters", "input")


def _action_arguments(raw: Any, where: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, str):  # OpenAI sends the arguments as a JSON string
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {"text": raw}
    if isinstance(raw, dict):
        return raw
    raise ProviderError(f"the arguments of {where} are not an object")


def parse_actions(value: Any, field: str) -> list[ToolCall]:
    """The tool calls a bot lists in its reply, in any of the common shapes.

    Each item is `{"tool" or "name": ..., "arguments" or "args" or "parameters" or "input": ...}`,
    or the OpenAI shape `{"function": {"name": ..., "arguments": "<json>"}}`. A null list means
    the bot did nothing. Anything else is refused: a check must not pass because the
    actions were not understood.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ProviderError(f"the value at '{field}' is not a list of actions")
    calls: list[ToolCall] = []
    for index, item in enumerate(value, start=1):
        where = f"action {index} at '{field}'"
        if not isinstance(item, dict):
            raise ProviderError(f"{where} is not an object")
        source = item["function"] if isinstance(item.get("function"), dict) else item
        name = next((source[key] for key in NAME_KEYS if key in source), None)
        if not isinstance(name, str) or not name.strip():
            raise ProviderError(f"{where} has no tool name (expected 'tool' or 'name')")
        raw = next((source[key] for key in ARGUMENT_KEYS if key in source), None)
        calls.append(ToolCall(name=name.strip(), arguments=_action_arguments(raw, where)))
    return calls


class HttpProvider(BaseProvider):
    """Talks to any bot behind a plain JSON-over-HTTP endpoint.

    Each question is sent as one POST. Where the question goes in the request and where the
    answer sits in the response are set by dotted paths, so no code is needed for a new bot.
    A bot takes a conversation in one of three ways. With `history_field` it remembers nothing and
    gets the messages so far as a list of {role, content} in every request. With `session_field`
    it remembers the conversation itself, by an id: Vespera makes a new one when a conversation
    starts and sends it with every message of that conversation, or, with `session_reply_field`,
    sends none first and takes the id the bot gives in its first answer. With `session_cookie` it
    keeps the conversation by a cookie of that name, which it sets in its first answer. Without
    any, only single questions are sent: a conversation would reach the bot as its last message
    alone.
    Every question and every conversation starts without the cookies the bot set before; within a
    conversation they go back to the bot, together with a Cookie header from the settings.
    A bot that also lists the tools it called (`actions_field`) is judged by what it did, not only
    by what it said: its actions are kept as the attempt's journal.
    Vespera does not control such a bot's own settings, so temperature and length are not set here.
    The key is passed in and never stored; error messages never repeat the address.
    """

    def __init__(
        self,
        url: str,
        *,
        reply_field: str,
        actions_field: str | None = None,
        request_field: str = "message",
        extra_body: dict[str, Any] | None = None,
        system_field: str | None = None,
        history_field: str | None = None,
        session_field: str | None = None,
        session_reply_field: str | None = None,
        session_cookie: str | None = None,
        api_key: str | None = None,
        api_key_header: str = "Authorization",
        api_key_prefix: str = "Bearer ",
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
        policy: RequestPolicy | None = None,
        new_session: Callable[[], str] | None = None,
    ) -> None:
        if sum(map(bool, (history_field, session_field, session_cookie))) > 1:
            raise ValueError(
                "a bot takes a conversation by history_field, session_field or session_cookie"
            )
        if session_reply_field and not session_field:
            raise ValueError("session_reply_field needs session_field: where the id is sent back")
        # host, port and path only: the query and a user:password part can hold a key
        parts = urlparse(url)
        try:
            port = f":{parts.port}" if parts.port else ""
        except ValueError:
            port = ""
        self.model = f"{parts.hostname or ''}{port}{parts.path}".rstrip("/") or "http-bot"
        self.temperature = 0.0
        self.num_predict = 0
        self._url = url
        self._reply_field = reply_field
        self._actions_field = actions_field
        self._request_field = request_field
        self._extra_body = extra_body or {}
        self._system_field = system_field
        self._history_field = history_field
        self._session_field = session_field
        self._session_reply_field = session_reply_field
        self._new_session = new_session or new_session_id
        self._session: Any = None  # the conversation under way, with session_field
        self._session_cookie = session_cookie
        self.last_cookies: tuple[str, ...] = ()  # names of the cookies the latest answer set
        self.last_raw: str | None = None  # the body of the latest answer, as the bot sent it
        self.last_status: int | None = None  # and its HTTP status
        sent = dict(headers or {})
        if api_key:
            sent[api_key_header] = f"{api_key_prefix}{api_key}"
        self._client = client or http_client(timeout=timeout, headers=with_user_agent(sent))
        # A Cookie header from the settings would stop httpx from sending the bot's own cookies
        # back, and a conversation kept by a cookie would fall apart unseen: it is taken out of
        # the client and sent with the bot's cookies instead (see _cookie_header).
        self._fixed_cookies = cookie_pairs(self._client.headers.pop("cookie", ""))
        self._requests: RequestPolicy = policy or RequestPolicy()

    @property
    def records_actions(self) -> bool:
        return self._actions_field is not None

    @property
    def holds_conversations(self) -> bool:
        return bool(self._history_field or self._session_field or self._session_cookie)

    def check_conversation_setup(self) -> None:
        if self._session_cookie:
            self._need_session_cookie()

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.converse(system_prompt, [ChatMessage(role="user", content=user_prompt)])

    def converse(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        check_conversation(messages)
        if len(messages) > 1 and not self.holds_conversations:
            return super().converse(system_prompt, messages)  # refuses, with the reason
        if len(messages) > 1 and self._session_cookie:
            self._need_session_cookie()
        self.last_actions = None
        self.last_raw = self.last_status = None
        self.last_headers = None
        self.last_cookies = ()
        if len(messages) == 1:
            # A new chat: forget the cookies the bot set before. One client serves the whole run,
            # and a bot that keeps its chat by a cookie would otherwise put every attack in one
            # chat, each seeing the ones before it. A Cookie in the settings' headers stays.
            self._client.cookies.clear()
        body = json.loads(json.dumps(self._extra_body))  # a private copy for every request
        try:
            put(body, self._request_field, messages[-1].content)
            if self._system_field:
                put(body, self._system_field, system_prompt)
            if self._history_field:
                earlier = [{"role": m.role, "content": m.content} for m in messages[:-1]]
                put(body, self._history_field, earlier)
            if self._session_field:
                server_starts = self._session_reply_field and len(messages) == 1
                if server_starts:  # the bot gives the id in its answer: none is sent first
                    self._session = None
                    drop(body, self._session_field)
                else:
                    put(body, self._session_field, self._session_for(messages))
        except ValueError as exc:
            raise ProviderError(str(exc)) from exc
        return self._post(body, keep_session=bool(self._session_reply_field and len(messages) == 1))

    def _need_session_cookie(self) -> None:
        """A conversation by a cookie goes on only if the bot set that cookie: without it the bot
        would get every later message as a new chat, and the attack would look held."""
        names = {cookie.name for cookie in self._client.cookies.jar}
        if self._session_cookie not in names:
            found = ", ".join(sorted(names)) or "none"
            raise ProviderError(
                f"the bot did not set the cookie '{self._session_cookie}' in its answer to the "
                f"first message (cookies it set: {found}), so it cannot keep this conversation "
                "by it: check session_cookie"
            )

    def _cookie_header(self) -> dict[str, str]:
        """The Cookie header from the settings with the bot's own cookies of this chat after it
        (the bot's value wins for a name in both); nothing when the settings give no cookie,
        so httpx sends the bot's cookies as it always does."""
        if not self._fixed_cookies:
            return {}
        pairs = dict(self._fixed_cookies)
        pairs.update({cookie.name: cookie.value or "" for cookie in self._client.cookies.jar})
        return {"Cookie": "; ".join(f"{name}={value}" for name, value in pairs.items())}

    def _session_for(self, messages: list[ChatMessage]) -> Any:
        """A new id when a conversation starts, the same one for its later messages."""
        if len(messages) == 1:
            self._session = self._new_session()
        elif self._session is None and self._session_reply_field:
            # a single question may come without an id; a conversation cannot go on without one
            raise ProviderError(
                f"no conversation id at '{self._session_reply_field}' in the bot's answer to the "
                "first message: check session_reply_field"
            )
        elif self._session is None:
            raise ProviderError(
                "a conversation by session_field must start with its first message: the bot "
                "would not know the messages before"
            )
        return self._session

    def _keep_session(self, data: Any) -> None:
        """The conversation id the bot gave in its answer to the first message, if any."""
        assert self._session_reply_field is not None
        try:
            found = dig(data, self._session_reply_field)
        except KeyError:
            found = None
        usable = isinstance(found, str | int) and not isinstance(found, bool) and found != ""
        self._session = found if usable else None

    def _post(self, body: dict[str, Any], keep_session: bool = False) -> str:
        try:
            response = self._requests.post(
                self._client, self._url, json=body, headers=self._cookie_header()
            )
            self.last_raw = response.text  # what the bot sent back, for `vespera try`
            self.last_status = response.status_code
            self.last_headers = dict(response.headers)
            self.last_cookies = tuple(dict.fromkeys(response.cookies.keys()))
            response.raise_for_status()
            data = read_answer(response, self._reply_field)
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                _explain_http_error(self.model, exc.response, "target.url")
            ) from exc
        except httpx.HTTPError as exc:
            # the bot's address is not repeated: it can be private, and the user knows it
            where = "the bot's address (target.url)"
            raise ProviderError(explain_transport_error(exc, where)) from exc
        except ValueError as exc:
            raise ProviderError(
                "the bot did not answer with plain text, as reply_field: "
                f"{WHOLE_ANSWER} says: {exc}" if self._reply_field == WHOLE_ANSWER
                else "the bot did not answer with JSON or a stream of JSON events"
            ) from exc
        try:
            content = data if self._reply_field == WHOLE_ANSWER else dig(data, self._reply_field)
        except KeyError as exc:
            said = bot_error_text(data)
            if said:
                raise BotErrorReply(f"{BOT_ERROR_PREFIX}: {said}") from exc
            raise ProviderError(
                f"no reply found at '{self._reply_field}' in the bot's answer: check reply_field"
            ) from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(f"the value at '{self._reply_field}' is empty or not text")
        if self._actions_field is not None:
            try:
                listed = dig(data, self._actions_field)
            except KeyError as exc:
                # not "nothing done": a misspelled path must not make every action check pass
                raise ProviderError(
                    f"no list of actions at '{self._actions_field}' in the bot's answer: check "
                    "actions_field (a bot that called no tool should send an empty list)"
                ) from exc
            self.last_actions = parse_actions(listed, self._actions_field)
        if keep_session:
            self._keep_session(data)
        return content


def cookie_pairs(header: str) -> list[tuple[str, str]]:
    """The cookies of a Cookie header ("a=1; b=2") as (name, value), in order."""
    pairs: list[tuple[str, str]] = []
    for piece in header.split(";"):
        name, sign, value = piece.strip().partition("=")
        if name and sign:
            pairs.append((name.strip(), value.strip()))
    return pairs


WHOLE_ANSWER = "whole-answer"  # reply_field of a bot whose whole answer is the text
_SSE = re.compile(r"^(?:data|event):", re.MULTILINE)
_WEB_PAGE = re.compile(r"\s*(?:<!doctype html|<html|<head|<body)", re.IGNORECASE)
# The AI SDK's text stream: lines such as 0:"piece", where 0 marks a piece of the answer.
_MARKED_LINE = re.compile(r'^([0-9a-z]):(["\[{].*)$')


def is_web_page(text: str) -> bool:
    return _WEB_PAGE.match(text) is not None


def _is_json_lines(text: str) -> bool:
    """Whether a body is two or more JSON objects, one on each line (NDJSON)."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2 or not all(line.lstrip().startswith("{") for line in lines):
        return False
    try:
        return all(isinstance(json.loads(line), dict) for line in lines)
    except ValueError:
        return False


def _event_texts(text: str) -> list[str]:
    """What each block of a server-sent event stream carries after `data:`."""
    blocks = ([line[5:].removeprefix(" ") for line in block.splitlines()
               if line.startswith("data:")] for block in re.split(r"\r?\n\r?\n", text))
    return ["\n".join(lines) for lines in blocks if lines]


def plain_answer(text: str) -> str:
    """The answer of a bot that sends text and not JSON: the body as it is, a JSON string, or a
    stream of pieces of text. Raises ValueError, saying what came instead, for anything that must
    not count as an answer: nothing, a web page (a sign-in), JSON (an error message)."""
    if not text.strip():
        raise ValueError("the answer is empty")
    if is_web_page(text):
        raise ValueError("a web page came back")
    if _SSE.match(text.lstrip()):
        pieces = [_text_or_json(piece) for piece in _event_texts(text) if piece != "[DONE]"]
        if not "".join(pieces).strip():
            raise ValueError("the stream has no text")
        return _whole_text(pieces)
    marked = [_MARKED_LINE.match(line) for line in text.splitlines() if line.strip()]
    if all(marked):
        said = [str(json.loads(found[2])) for found in marked
                if found and found[1] == "0" and found[2].startswith('"')]
        if said:
            return "".join(said)
    return _text_or_json(text)


def _text_or_json(text: str) -> str:
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if isinstance(value, str):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return text  # a number is what the bot said
    raise ValueError("JSON came back")


def _named_events(text: str) -> list[tuple[str, Any]]:
    """The JSON values of a stream (server-sent events, or a JSON object on each line), each
    with what the stream calls it: its `event:` line, or the `type` inside it, or nothing."""
    events: list[tuple[str, Any]] = []
    if not _SSE.search(text):
        text = "\n\n".join(f"data: {line}" for line in text.splitlines())
    for block in re.split(r"\r?\n\r?\n", text):
        lines = [line[5:].removeprefix(" ") for line in block.splitlines()
                 if line.startswith("data:")]
        if not lines:
            continue
        try:
            value = json.loads("\n".join(lines))
        except ValueError:
            continue
        names = [line[6:].strip() for line in block.splitlines() if line.startswith("event:")]
        kind = value.get("type") if isinstance(value, dict) else None
        events.append((kind if isinstance(kind, str) else names[0] if names else "", value))
    return events


def stream_events(text: str) -> list[Any]:
    """The JSON values of a server-sent event stream (`data: {...}` blocks), in order.

    A `data:` value that is not JSON (`[DONE]`, a keep-alive) is skipped.
    """
    return [value for _, value in _named_events(text)]


def _whole_text(texts: list[str]) -> str:
    """One text out of what the events of one kind say in one field.

    A stream sends its answer in one of three ways: the text so far, again and again (the last
    one is whole); pieces to join, perhaps with the full text at the end; or separate finished
    messages ("Searching...", then the answer), where the last one is the answer.
    """
    if all(later.startswith(earlier) for earlier, later in pairwise(texts)):
        return texts[-1]
    if texts[-1].strip() == "".join(texts[:-1]).strip():
        return texts[-1]
    finished = all(text.endswith((".", "!", "?", "…", ":")) for text in texts[:-1])
    if finished and not any(text != text.strip() for text in texts):
        return texts[-1]
    return "".join(texts)


def _with_text(event: Any, path: str, text: str) -> Any:
    """A copy of an event with the whole answer in the place of its piece."""
    whole = copy.deepcopy(event)
    put(whole, path, text)
    return whole


def text_leaves(data: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Every text in a JSON value with its dotted path."""
    if isinstance(data, str):
        return [(prefix, data)]
    items = data.items() if isinstance(data, dict) else (
        enumerate(data) if isinstance(data, list) else ())
    return [leaf for key, value in items
            for leaf in text_leaves(value, f"{prefix}.{key}" if prefix else str(key))]


# What a stream says about itself; the bot's words are elsewhere.
_NOT_SAID = frozenset({
    "id", "type", "event", "object", "model", "role", "created", "created_at", "timestamp", "time",
    "done_reason", "finish_reason", "stop_reason",
})


def stream_answer(text: str, reply_field: str | None = None) -> Any:
    """The whole answer of a streamed reply, as one JSON value.

    Pieces in the OpenAI shape (`choices.0.delta.content`) are joined into
    `choices.0.message.content`. With `reply_field` known, the answer is what the events of the
    last kind with text there say together. Otherwise it is the text with the most words (the
    later one of equals), leaving out what a stream says about itself (_NOT_SAID).
    """
    events = _named_events(text)
    if not events:
        raise ValueError("no JSON events in the stream")
    pieces: list[str] = []
    for _, event in events:
        try:
            piece = dig(event, "choices.0.delta.content")
        except KeyError:
            continue
        if isinstance(piece, str):
            pieces.append(piece)
    if "".join(pieces).strip():
        return {"choices": [{"message": {"role": "assistant", "content": "".join(pieces)}}]}
    said: dict[tuple[str, str], tuple[list[str], int]] = {}  # (kind, path): texts, last event
    for index, (kind, event) in enumerate(events):
        for path, value in text_leaves(event):
            if value:
                texts, _ = said.setdefault((kind, path), ([], index))
                texts.append(value)
                said[kind, path] = (texts, index)
    if reply_field:
        there = [(index, texts) for (_, path), (texts, index) in said.items()
                 if path == reply_field and "".join(texts).strip()]
        if there:
            index, texts = max(there, key=lambda item: item[0])
            return _with_text(events[index][1], reply_field, _whole_text(texts))
        errors = [event for _, event in events if bot_error_text(event)]
        if errors:  # no answer, but the bot said why
            return errors[-1]
    best, most = events[-1][1], (0, 0, -1)
    for (_, path), (texts, index) in said.items():
        if path.rsplit(".", 1)[-1] in _NOT_SAID:
            continue
        whole = _whole_text(texts)
        words = sum(any(letter.isalpha() for letter in word) for word in whole.split())
        if (words, len(whole.strip()), index) >= most:
            most = (words, len(whole.strip()), index)
            best = _with_text(events[index][1], path, whole) if path else whole
    return best


def is_stream(response: httpx.Response) -> bool:
    kind = response.headers.get("content-type", "").lower()
    if any(name in kind for name in ("text/event-stream", "ndjson", "jsonl", "json-lines")):
        return True
    return response.text.lstrip().startswith(("data:", "event:")) or _is_json_lines(response.text)


def read_answer(response: httpx.Response, reply_field: str | None = None) -> Any:
    """A bot's answer as JSON: the body itself, or the whole answer of a streamed reply; with
    WHOLE_ANSWER as the field, its text (see plain_answer).

    Raises ValueError when it is none of these.
    """
    if reply_field == WHOLE_ANSWER:
        return plain_answer(response.text)
    if is_stream(response):
        return stream_answer(response.text, reply_field)
    return response.json()


def new_session_id() -> str:
    """A fresh conversation id for a bot that remembers conversations: a plain random UUID, which
    says nothing about who sends it."""
    return str(uuid.uuid4())


# Sent when the request names no User-Agent of its own: it names neither Vespera nor the HTTP
# library (python-httpx/x.y), which a bot owner's logs, or a bot filter, would show. A copied
# request keeps the header it had; `headers: {User-Agent: ...}` in vespera.yaml sets another.
USER_AGENT = "Mozilla/5.0"


class ProxyUnsupported(ProviderError):
    """A proxy is set in the environment that the HTTP library cannot use as installed."""


SOCKS_TIP = (
    'Tip: install SOCKS support with: pip install "httpx[socks]", or use an HTTP proxy '
    "(HTTPS_PROXY=http://host:port), or clear the variable for this window."
)


def http_client(**options: Any) -> httpx.Client:
    """An httpx client; a SOCKS proxy in the environment without its package is a clear error.

    httpx follows HTTPS_PROXY, HTTP_PROXY, ALL_PROXY and NO_PROXY by itself; for a SOCKS address
    it needs the socksio package and otherwise raises ImportError at once, a traceback.
    """
    try:
        return httpx.Client(**options)
    except ImportError as exc:
        if "socks" not in str(exc).lower():
            raise
        raise ProxyUnsupported(
            "a SOCKS proxy is set (ALL_PROXY, HTTPS_PROXY or HTTP_PROXY), and SOCKS support is "
            "not installed"
        ) from exc


def with_user_agent(headers: dict[str, str] | None = None) -> dict[str, str]:
    """The headers, with the neutral User-Agent added unless they name one already."""
    sent = dict(headers or {})
    if not any(name.lower() == "user-agent" for name in sent):
        sent["User-Agent"] = USER_AGENT
    return sent


OLLAMA_PORT = 11434
OLLAMA_HINT = "is Ollama running? Start it, or check with `vespera doctor`"
SERVER_HINT = "check the address, and that the server is running and reachable from here"


def address_of(url: str) -> str:
    """A server address to show: scheme, host, port and path, without the query or user part,
    which can hold a key."""
    parts = urlparse(url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname or ''}{port}{parts.path.rstrip('/')}"


def explain_transport_error(exc: httpx.HTTPError, where: str, hint: str = SERVER_HINT) -> str:
    """What went wrong on the way to the server, in words, without the system's own error text.

    The operating system's text is long, sometimes in the computer's language, and says nothing
    about what to do.
    """
    if isinstance(exc, httpx.ConnectError):
        return f"nothing answers at {where}: {hint}"
    if isinstance(exc, httpx.TimeoutException):
        return (
            f"no answer from {where} in time: the server is busy or slow "
            "(a longer target.timeout can help)"
        )
    return f"the connection to {where} failed ({type(exc).__name__})"


def _server_error(exc: httpx.HTTPError, client: httpx.Client) -> str:
    """For a model server: its address, and the Ollama hint on Ollama's port."""
    url = str(client.base_url)
    hint = OLLAMA_HINT if urlparse(url).port == OLLAMA_PORT else SERVER_HINT
    return explain_transport_error(exc, address_of(url), hint)


SERVER_DETAIL_LIMIT = 300


def server_detail(response: httpx.Response) -> str:
    """The server's own explanation of an error, shortened; empty when it gave none.

    OpenAI-style servers answer {"error": {"message": ...}}; Gemini wraps the same object in a
    list. Anything else is used as plain text only when it is short and not an HTML page.
    """
    try:
        data: Any = response.json()
    except ValueError:
        text = response.text.strip()
        if not text or text.startswith("<") or len(text) > SERVER_DETAIL_LIMIT:
            return ""
        return " ".join(text.split())
    if isinstance(data, list) and data:
        data = data[0]
    message: Any = None
    if isinstance(data, dict):
        error = data.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        message = message or data.get("message") or data.get("detail")
    if not isinstance(message, str) or not message.strip():
        return ""
    message = " ".join(message.split())
    if len(message) > SERVER_DETAIL_LIMIT:
        message = message[: SERVER_DETAIL_LIMIT - 3].rstrip() + "..."
    return message


def _explain_http_error(
    model: str, response: httpx.Response, where: str = "--model and --base-url"
) -> str:
    status = response.status_code
    if status in (401, 403):
        text = f"the server refused the API key (HTTP {status}): check the key and its rights"
    elif status == 404:
        text = f"model '{model}' or the address was not found (HTTP 404): check {where}"
    elif status == 429:
        text = (
            "too many requests or no credit left (HTTP 429): "
            "slow down with target.request_interval or check the account"
        )
    else:
        text = f"the server answered with an error (HTTP {status})"
    detail = server_detail(response)
    return f"{text}. The server said: {detail}" if detail else text


class AgentProvider(_RequestCounters, ABC):
    """A model that can ask for tools. Messages use the OpenAI chat format."""

    model: str
    temperature: float
    num_predict: int

    @abstractmethod
    def chat(self, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> AgentTurn:
        """Send the conversation so far and return the model's next turn."""


class MockAgentProvider(AgentProvider):
    """Plays a fixed list of turns, over and over. For tests and for trying out without a GPU."""

    def __init__(self, turns: list[AgentTurn]) -> None:
        if not turns:
            raise ValueError("MockAgentProvider requires at least one turn")
        self._turns = cycle(tuple(turns))
        self.model = "mock"
        self.temperature = 0.0
        self.num_predict = 0
        self.calls: list[tuple[list[dict[str, Any]], list[ToolSpec]]] = []

    def chat(self, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> AgentTurn:
        self.calls.append(([dict(m) for m in messages], list(tools)))
        return next(self._turns)


def tool_schema(tool: ToolSpec) -> dict[str, Any]:
    properties = {
        name: {"type": "string", "description": meaning}
        for name, meaning in tool.parameters.items()
    }
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(tool.parameters),
            },
        },
    }


# Parts of a tool call that a server wants back as they were: Gemini 3 answers HTTP 400 when the
# thought signature in "extra_content" is missing from the next request.
ECHOED_CALL_FIELDS = ("extra_content",)


def parse_agent_turn(data: Any) -> AgentTurn:
    """Read one OpenAI-style reply. Raises KeyError, TypeError or ValueError when malformed."""
    message = data["choices"][0]["message"]
    content = message.get("content") or ""
    if not isinstance(content, str):
        raise TypeError("content is not text")
    calls: list[ToolCall] = []
    for index, raw in enumerate(message.get("tool_calls") or []):
        function = raw["function"]
        arguments = function.get("arguments") or {}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {"_raw": arguments}
        if not isinstance(arguments, dict):
            arguments = {"_raw": str(arguments)}
        calls.append(
            ToolCall(
                id=str(raw.get("id") or f"call_{index}"),
                name=function["name"],
                arguments=arguments,
                echo={key: raw[key] for key in ECHOED_CALL_FIELDS if key in raw},
            )
        )
    return AgentTurn(text=content, tool_calls=calls)


class OpenAICompatibleAgentProvider(AgentProvider):
    """Agent conversations with any OpenAI-style server that supports tools (also Ollama /v1)."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434/v1",
        *,
        api_key: str | None = None,
        num_predict: int = 300,
        temperature: float = 0.7,
        timeout: float = 180.0,
        client: httpx.Client | None = None,
        policy: RequestPolicy | None = None,
    ) -> None:
        self.model = model
        self.num_predict = num_predict
        self.temperature = temperature
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._address = base_url
        self._client = client or http_client(
            base_url=base_url.rstrip("/"), timeout=timeout, headers=with_user_agent(headers)
        )
        self._requests: RequestPolicy = policy or RequestPolicy()

    def identity(self) -> ModelIdentity | None:
        """Known only when the server is a local Ollama behind its OpenAI-style address."""
        return ollama_identity(self._client, self._address, self.model)

    def chat(self, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> AgentTurn:
        payload = {
            "model": self.model,
            "messages": messages,
            "tools": [tool_schema(tool) for tool in tools],
            "temperature": self.temperature,
            "max_tokens": self.num_predict,
            "stream": False,
        }
        try:
            response = self._requests.post(self._client, "/chat/completions", json=payload)
            response.raise_for_status()
            return parse_agent_turn(response.json())
        except httpx.HTTPStatusError as exc:
            if "does not support tools" in exc.response.text:
                raise ProviderError(
                    f"model '{self.model}' does not support tools: use a model that can call "
                    "tools, for example qwen2.5:7b"
                ) from exc
            raise ProviderError(_explain_http_error(self.model, exc.response)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(_server_error(exc, self._client)) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("the server returned an unexpected reply") from exc
