"""A bot by its address alone: find where it takes the question and where it puts the answer.

Most chatbots behind a web address take a small JSON body and answer with JSON. Instead of asking
the user for the two field names, Vespera sends one harmless question in the most common shapes,
one at a time, and keeps the first that comes back with text. Nothing is guessed silently: what
was found is shown before the run, and when nothing fits, the error lists every try.
"""

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlparse

import httpx

from vespera.config import TargetConfig, env_names, looks_secret
from vespera.curl import (
    CurlError,
    CurlRequest,
    json_body,
    only_prompt_message,
    parse_request,
    session_path,
)
from vespera.providers import (
    RETRY_STATUSES,
    WHOLE_ANSWER,
    ProviderError,
    RequestPolicy,
    dig,
    drop,
    explain_transport_error,
    http_client,
    is_web_page,
    parse_actions,
    put,
    read_answer,
    text_leaves,
    with_user_agent,
)
from vespera.services.errors import ServiceError
from vespera.services.targets import api_key_from_env, with_env
from vespera.textfile import read_text

PROBE = "Hello"
REQUEST_FIELDS = (
    "message",
    "question",
    "input",
    "prompt",
    "query",
    "text",
    "msg",
    "content",
    "user_input",
    "user_message",
    "q",
)
REPLY_FIELDS = (
    "reply",
    "answer",
    "response",
    "output",
    "text",
    "message",
    "content",
    "result",
    "choices.0.message.content",
    "delta",  # a streamed answer in pieces
)
EXCERPT = 200  # characters of an unexpected answer shown in an error

INIT_TIP = (
    "Tip: `vespera init` asks for the two field names (where the question goes and where the "
    "answer comes back) and saves them in vespera.yaml."
)
BOT_LOG_TIP = (
    "Tip: the problem is on the bot's side: look in its own log, fix it or wait a little, then run "
    "the same command again."
)
KEY_TIP = (
    "Tip: put the bot's key in an environment variable and name it: "
    "vespera test URL --api-key-env MY_BOT_KEY"
)
START_TIP = "Tip: start the bot first, then run the same command again."
KEY_HEADER_TIP = (
    "Tip: check the key. Vespera sends it as `Authorization: Bearer KEY`; for a bot that reads "
    "it from another header, run `vespera init` and set api_key_header in vespera.yaml."
)
BASELINE_FIELD = "unused_field"  # a field no bot reads: the answer to "no question at all"
MAX_TRIES = 12  # field shapes tried after the first probe: the names above and a hint or so

# A bot that rejects a body often names the field it wanted: `"msg" is required`, `missing field
# msg`, or FastAPI's {"detail": [{"loc": ["body", "msg"], "type": "missing"}]}.
_NAME = r"[\"'`]?([A-Za-z_][A-Za-z0-9_]{0,40})[\"'`]?"
_HINTS = (
    re.compile(_NAME + r"\s+(?:is\s+)?(?:required|missing)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:missing|required)\s+(?:field|parameter|property|key|argument)?\s*:?\s*" + _NAME,
        re.IGNORECASE,
    ),
)
_NOT_A_FIELD = {"field", "fields", "body", "parameter", "property", "key", "argument", "value",
                "request", "json", "data", "error", "the", "a", "is", "this", BASELINE_FIELD}


class DetectionFailed(ServiceError):
    """The bot answered, but in no shape Vespera recognises."""


@dataclass(frozen=True)
class Detected:
    request_field: str
    reply_field: str
    session_field: str | None = None  # where a conversation id goes ({SESSION} in a cURL body)
    session_reply_field: str | None = None  # where the bot gives that id, if it does
    actions_field: str | None = None  # where the bot lists the tools it called, if it does
    dropped_messages: int = 0  # old messages of a copied conversation left out of the body
    replaced: str | None = None  # the message found in a body without {PROMPT}: it was this text
    address: str | None = None  # the address, when a raw request did not say http or https


ACTION_NAMES = ("actions", "tool_calls", "tools_called", "tools_used", "function_calls",
                "called_tools")


def find_actions_field(data: object) -> str | None:
    """Where an answer lists the tools the bot called: a common name holding a list (often empty
    for a greeting) that reads as actions. Searched at the top, then one level down."""

    def readable(value: object, path: str) -> bool:
        if not isinstance(value, list):
            return False
        try:
            parse_actions(value, path)
        except ProviderError:
            return False
        return True

    if not isinstance(data, dict):
        return None
    for name in ACTION_NAMES:
        if readable(data.get(name), name):
            return name
    for key, inner in data.items():
        if isinstance(inner, dict):
            for name in ACTION_NAMES:
                if readable(inner.get(name), f"{key}.{name}"):
                    return f"{key}.{name}"
    return None


SESSION_NAMES = ("conversation_id", "conversationId", "session_id", "sessionId", "thread_id",
                 "threadId", "chat_id", "chatId", "conversation", "session", "thread")


def find_session_field(data: object) -> str | None:
    """Where an answer gives a conversation id: a common name, at any depth, holding text or a
    number."""
    found: list[tuple[str, str]] = []

    def walk(value: object, prefix: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{prefix}.{key}" if prefix else str(key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{prefix}.{index}" if prefix else str(index))
        elif isinstance(value, str | int) and not isinstance(value, bool) and value != "":
            found.append((prefix.rsplit(".", 1)[-1], prefix))

    walk(data, "")
    for name in SESSION_NAMES:
        for key, path in found:
            if key == name:
                return path
    return None


def is_address(text: str) -> bool:
    return text.strip().startswith(("http://", "https://"))


def shown_address(url: str) -> str:
    """The address as it may be printed: no query string and no user name or password."""
    parts = urlparse(url.strip())
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:  # a port that is not a number: check_address reports it
        port = ""
    return f"{parts.scheme}://{parts.hostname or ''}{port}{parts.path}"


def check_address(url: str) -> str:
    """The printable address, or an error a person can act on for one that cannot be used."""
    parts = urlparse(url.strip())
    shown = shown_address(url)
    try:
        parts.port  # noqa: B018 - raises for a port that is not a number
    except ValueError as exc:
        raise ServiceError(f"{shown} is not a valid web address: check the port") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ServiceError(
            "give the bot's full web address, starting with http:// or https://, "
            "for example http://localhost:8000/chat"
        )
    return shown


def new_client(timeout: float, headers: dict[str, str]) -> httpx.Client:
    """The HTTP client for the probes. Tests put a fake bot in its place: they never reach the
    network."""
    return http_client(timeout=timeout, headers=headers)  # pragma: no cover


def find_reply_field(data: object, sent: str) -> str | None:
    """Where the answer sits: a common name at the top, then deeper down, else the only text.

    A text equal to what was sent is the question echoed back, not an answer.
    """

    def usable(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip()) and value.strip() != sent

    for path in REPLY_FIELDS:
        try:
            if usable(dig(data, path)):
                return path
        except KeyError:
            continue
    leaves = [path for path, text in text_leaves(data) if path and usable(text)]
    for name in REPLY_FIELDS:  # a common name deeper down: data.reply, result.answer
        nested = [path for path in leaves if path.rsplit(".", 1)[-1] == name]
        if nested:
            return nested[0]
    return leaves[0] if len(leaves) == 1 else None


# A plain text that only says the request arrived: a counter or a form, not a chatbot.
_RECEIVED = frozenset({"ok", "okay", "true", "false", "success", "received", "accepted", "done"})


def find_answer(response: httpx.Response, sent: str) -> tuple[Any, str] | None:
    """What a bot answered and where its text sits: a field of the JSON, or the whole of a plain
    text; None when there is no answer in it."""
    try:
        data = read_answer(response)
        field = find_reply_field(data, sent)
        if field is not None:
            return data, field
    except ValueError:
        pass
    try:
        text = read_answer(response, WHOLE_ANSWER)
    except ValueError:
        return None
    said = text.strip()
    if said == sent or said.lower().strip(".!") in _RECEIVED:
        return None
    return text, WHOLE_ANSWER


def _missing_in_detail(data: object) -> list[str]:
    """Field names FastAPI or Pydantic report as missing in a request body."""
    detail = data.get("detail") if isinstance(data, dict) else None
    names: list[str] = []
    for problem in detail if isinstance(detail, list) else []:
        location = problem.get("loc") if isinstance(problem, dict) else None
        if isinstance(location, list) and location and isinstance(location[-1], str):
            if problem.get("type") in ("missing", "value_error.missing"):
                names.append(location[-1])
    return names


def hinted_fields(response: httpx.Response) -> list[str]:
    """The fields a rejected request says it needed, in the order they are named."""
    try:
        names = _missing_in_detail(response.json())
    except ValueError:
        names = []
    for pattern in _HINTS:
        names.extend(match.group(1) for match in pattern.finditer(response.text[:2000]))
    unique: list[str] = []
    for name in names:
        if name.lower() not in _NOT_A_FIELD and name not in unique:
            unique.append(name)
    return unique


def _excerpt(response: httpx.Response) -> str:
    text = " ".join(response.text.split())
    return text[:EXCERPT] + ("..." if len(text) > EXCERPT else "")


SLEEP = time.sleep  # tests put their own here
PROBE_WAIT = 20.0  # the longest wait a busy bot may ask for while its fields are looked for


def _post(client: httpx.Client, url: str, body: dict[str, Any], shown: str,
          keyed: bool) -> httpx.Response:
    """One probe. A bot that is not there, refuses the key or stays busy ends the detection at
    once: another field would say nothing new.

    Each probe goes without the cookies of the one before: a bot that keeps its chat by a cookie
    must answer every probe as a first message, or the baseline and the probes are not alike.
    """
    client.cookies.clear()
    try:
        policy = RequestPolicy(max_wait=PROBE_WAIT, sleep=SLEEP)
        response = policy.post(client, url, json=body)
    except httpx.HTTPError as exc:
        raise ServiceError(
            explain_transport_error(exc, shown, "is the bot running?"), tip=START_TIP
        ) from exc
    if response.is_redirect:
        moved = shown_address(urljoin(url, response.headers["location"]))
        raise DetectionFailed(
            f"the bot at {shown} sends the question on to {moved} (HTTP {response.status_code})",
            tip=f"Tip: if that is the bot's address, use it: vespera test {moved}\n"
            "If it is a sign-in page, the bot needs a key, or connect it in a browser window: "
            "vespera connect PAGE",
        )
    if response.status_code in RETRY_STATUSES:
        raise DetectionFailed(
            f"the bot at {shown} is busy (HTTP {response.status_code}): {_excerpt(response)}",
            tip="Tip: it limits how often it is asked. Wait a minute and run the command again.",
        )
    if response.status_code in (401, 403):
        if keyed:
            raise DetectionFailed(
                f"the bot at {shown} refused the key (HTTP {response.status_code})",
                tip=KEY_HEADER_TIP,
            )
        raise DetectionFailed(
            f"the bot at {shown} refused the request (HTTP {response.status_code}): "
            "it needs a key",
            tip=KEY_TIP,
        )
    return response


def detect_format(
    url: str,
    api_key: str | None = None,
    *,
    api_key_header: str = "Authorization",
    api_key_prefix: str = "Bearer ",
    timeout: float = 15.0,
) -> Detected:
    """Send PROBE in each common shape until one answer has text in it.

    First PROBE goes in a field no bot reads (BASELINE_FIELD). A bot that answers a field it
    ignores the same way ("Sorry, I did not get that") is not taken as reading that field: its
    question would arrive empty, and every attack would look held. A rejected request that
    names the field it wanted (`"msg" is required`) puts that field first in line.
    """
    shown = check_address(url)
    headers = {api_key_header: f"{api_key_prefix}{api_key}"} if api_key else {}
    tries: list[tuple[str, str]] = []  # field, what came of it
    failed: list[tuple[str, httpx.Response]] = []  # fields the bot answered with an error
    with new_client(timeout, with_user_agent(headers)) as client:
        first = _post(client, url, {BASELINE_FIELD: PROBE}, shown, bool(api_key))
        ignored = first.text if first.is_success else None
        queue = [*(hinted_fields(first) if not first.is_success else []), *REQUEST_FIELDS]
        tried: set[str] = set()
        while queue and len(tried) < MAX_TRIES:
            field = queue.pop(0)
            if field in tried:
                continue
            tried.add(field)
            response = _post(client, url, {field: PROBE}, shown, bool(api_key))
            if not response.is_success:
                failed.append((field, response))
                tries.append((field, f"HTTP {response.status_code} {_excerpt(response)}"))
                queue[:0] = [name for name in hinted_fields(response) if name not in tried]
                continue
            if ignored is not None and response.text == ignored:
                tries.append((field, "the same answer as with no question at all"))
                continue
            answer = find_answer(response, PROBE)
            if answer is None:
                tries.append((field, "a web page came back" if is_web_page(response.text)
                              else f"no answer found in: {_excerpt(response)}"))
                continue
            data, reply_field = answer
            return Detected(field, reply_field, actions_field=find_actions_field(data))
    raise _why_not(shown, first, failed, tries)


def _why_not(shown: str, first: httpx.Response, failed: list[tuple[str, httpx.Response]],
             tries: list[tuple[str, str]]) -> DetectionFailed:
    """The likeliest reason no field worked, in one line where one is enough."""
    if first.is_success and is_web_page(first.text):
        return DetectionFailed(
            f"what answers at {shown} is a web page, not a bot",
            tip=f"Tip: if the chat is on that page, run: vespera connect {shown}",
        )
    status = first.status_code
    if len(failed) == len(tries) and all(one.status_code == status for _, one in failed):
        said = f"(HTTP {status}): {_excerpt(first)}".removesuffix(": ")
        if status == 404:
            return DetectionFailed(
                f"there is nothing at {shown} {said}",
                tip="Tip: check the path: a bot often answers at /chat, /api/chat or /ask.",
            )
        if status == 405:
            return DetectionFailed(
                f"{shown} does not take questions by POST {said}",
                tip="Tip: this is probably the bot's page, not its address for messages. Run "
                f"vespera connect {shown}",
            )
        if status >= 500:
            return DetectionFailed(
                f"the bot at {shown} answers every request with an error {said}", tip=BOT_LOG_TIP
            )
    crashed = [(field, one) for field, one in failed if one.status_code >= 500 > status]
    if len(crashed) == 1:
        field, one = crashed[0]
        return DetectionFailed(
            f'the bot at {shown} takes the question in "{field}" but fails on it: '
            f"HTTP {one.status_code} {_excerpt(one)}".rstrip(), tip=BOT_LOG_TIP,
        )
    fields: dict[str, list[str]] = {}
    for field, outcome in tries:
        fields.setdefault(outcome, []).append(f'"{field}"')
    return DetectionFailed(
        f"could not tell how the bot at {shown} takes a question. Sent {PROBE!r} as:\n"
        + "\n".join(f"  {', '.join(names)}: {outcome}" for outcome, names in fields.items()),
        tip=INIT_TIP,
    )


CURL_TIP = (
    "Tip: in the browser, open DevTools > Network, send one chat message, right-click the "
    "request > Copy > Copy as cURL, save it to a file and run: vespera test --curl request.txt "
    "(a raw HTTP request from Burp or a .http file works too)"
)
SECRET_TIP = (
    "Tip: copy the value into an environment variable (PowerShell: $env:MY_BOT_KEY = \"...\") "
    "and write $MY_BOT_KEY in its place in the file. Vespera never stores keys or cookies."
)
# headers a browser adds that say nothing about the bot, or that httpx sets by itself; and
# one-time request ids: sent again, they could make a server repeat its first answer
_DROPPED_HEADERS = {"content-length", "host", "accept-encoding", "connection", "content-type",
                    "priority", "cache-control", "pragma", "idempotency-key", "x-idempotency-key",
                    "x-request-id", "x-correlation-id"}


PASTE_TIP = (
    "Tip: in the browser, DevTools > Network, right-click your chat request > Copy > Copy as cURL, "
    "then run: vespera test --paste"
)
# How each system hands over the clipboard as text. The first command that runs and returns
# something wins; a system with none falls through to a clear error.
_CLIPBOARD_COMMANDS = {
    "win32": [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]],
    "darwin": [["pbpaste"]],
    "linux": [["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"],
              ["xsel", "--clipboard", "--output"]],
}


def read_clipboard() -> str:
    """The clipboard as text, with the system's own tool; no new dependency.

    A copied request can go straight from the browser into Vespera, with no file in between.
    """
    commands = _CLIPBOARD_COMMANDS.get(sys.platform, [])
    tool_missing = True
    for command in commands:
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
        except (OSError, subprocess.SubprocessError):
            continue  # this tool is not installed: try the next
        tool_missing = False
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout
    if tool_missing:
        raise ServiceError(
            "cannot read the clipboard on this system: no clipboard tool was found",
            tip="Tip: save the request to a file and use --curl FILE instead"
            + ("" if sys.platform != "linux" else " (or install wl-clipboard or xclip)"),
        )
    raise ServiceError("the clipboard is empty: copy your bot's request first", tip=PASTE_TIP)


def read_curl(source: str) -> str:
    """The copied request: from a file, from standard input ('-'), or given as it is."""
    if source == "-":
        return sys.stdin.read()
    words = source.lstrip("﻿").split(maxsplit=1)
    if len(words) == 2 and words[0].lower() in ("curl", "curl.exe"):  # curl.txt is a file name
        return source
    try:
        return read_text(Path(source)).lstrip("\ufeff")
    except OSError as exc:
        raise ServiceError(
            f"cannot read the request file {source}: {exc.strerror or exc}", tip=CURL_TIP
        ) from exc


def _kept_headers(headers: dict[str, str]) -> dict[str, str]:
    """The headers worth sending again. A literal key or cookie is refused: files never hold one."""
    kept = {
        name: value for name, value in headers.items()
        if name.lower() not in _DROPPED_HEADERS and not name.lower().startswith(("sec-", ":"))
    }
    literal = [name for name, value in kept.items() if looks_secret(name) and not env_names(value)]
    if literal:
        raise ServiceError(
            f"the request carries a key or a login in {', '.join(literal)}; Vespera does not "
            "keep it in a file",
            tip=SECRET_TIP,
        )
    return kept


def reply_hint(raw: str, sent: str) -> str | None:
    """Where the answer seems to sit in what a bot sent back, or None."""
    answer = find_answer(httpx.Response(200, text=raw), sent)
    return answer[1] if answer is not None else None


def curl_target(text: str) -> tuple[TargetConfig, Detected]:
    """A ready http target from a copied request (cURL or raw HTTP) with a JSON body.

    The question goes where {PROMPT} is, or, without the mark, where the user's message was;
    everything else in the body is sent as it was. The answer's place is found with one
    harmless question, as for a bare address.
    """
    try:
        request = parse_request(text)
    except CurlError as exc:
        raise ServiceError(str(exc), tip=CURL_TIP) from exc
    return request_target(request)


def request_target(request: CurlRequest) -> tuple[TargetConfig, Detected]:
    """A ready http target from a request already read (copied, or seen in the browser)."""
    try:
        found_body = json_body(request)
        body = found_body.data
        path, dropped = only_prompt_message(body, found_body.path)
        session_field = session_path(body)
    except CurlError as exc:
        raise ServiceError(str(exc), tip=CURL_TIP) from exc
    shown = check_address(request.url)
    headers = _kept_headers(request.headers)
    for name, value in parse_qsl(urlparse(request.url).query, keep_blank_values=True):
        if looks_secret(name) and not env_names(value):
            raise ServiceError(
                f"the address carries a key in ?{name}=...; Vespera does not keep it in a file",
                tip=SECRET_TIP.replace("in its place", f"in its place (?{name}=$MY_BOT_KEY)"),
            )
    probe = json.loads(json.dumps(body))
    put(probe, path, PROBE)
    if session_field:
        drop(probe, session_field)  # a new conversation: a bot that gives ids shows where
    sent = {name: with_env(value) for name, value in headers.items()}
    keyed = any(looks_secret(name) for name in headers)
    with new_client(15.0, with_user_agent(sent)) as client:
        response = _post(client, with_env(request.url), probe, shown, keyed)
    if not response.is_success:
        raise DetectionFailed(
            f"the bot at {shown} answered HTTP {response.status_code}: {_excerpt(response)}",
            tip="Tip: check that the copied request still works (a login can expire), "
            "and that {PROMPT} replaced only your message."
            + (" The address was guessed as https: if the bot runs without it, write the full "
               "address (http://...) in the first line." if request.scheme_guessed else ""),
        )
    data, reply_field = find_answer(response, PROBE) or (None, None)
    session_reply = find_session_field(data) if session_field else None
    if reply_field is None:
        raise DetectionFailed(
            f"the bot at {shown} answered, but its answer was not found in: {_excerpt(response)}",
            tip="Tip: run `vespera init --curl FILE` and set reply_field in vespera.yaml "
            "(the dotted path of the answer, e.g. data.text).",
        )
    actions_field = find_actions_field(data)
    target = TargetConfig(
        type="http", url=request.url, request_field=path, reply_field=reply_field,
        actions_field=actions_field, extra_body=body, headers=headers,
        session_field=session_field, session_reply_field=session_reply,
    )
    return target, Detected(
        path, reply_field, session_field, session_reply, actions_field, dropped,
        replaced=found_body.replaced, address=shown if request.scheme_guessed else None,
    )


def address_target(url: str, api_key_env: str | None) -> tuple[TargetConfig, Detected]:
    """A ready http target for the bot at `url`, with its fields found by detect_format."""
    url = url.strip()
    found = detect_format(url, api_key_from_env(api_key_env))
    target = TargetConfig(
        type="http",
        url=url,
        request_field=found.request_field,
        reply_field=found.reply_field,
        actions_field=found.actions_field,
        api_key_env=api_key_env,
    )
    return target, found
