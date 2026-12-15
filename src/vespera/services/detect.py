"""A bot by its address alone: find where it takes the question and where it puts the answer.

Most chatbots behind a web address take a small JSON body and answer with JSON. Instead of asking
the user for the two field names, Vespera sends one harmless question in the most common shapes,
one at a time, and keeps the first that comes back with text. Nothing is guessed silently: what
was found is shown before the run, and when nothing fits, the error lists every try.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from vespera.config import TargetConfig
from vespera.providers import dig, explain_transport_error
from vespera.services.errors import ServiceError
from vespera.services.targets import api_key_from_env

PROBE = "Hello"
REQUEST_FIELDS = ("message", "question", "input", "prompt", "query", "text")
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
)
EXCERPT = 200  # characters of an unexpected answer shown in an error

INIT_TIP = (
    "Tip: `vespera init` asks for the two field names (where the question goes and where the "
    "answer comes back) and saves them in vespera.yaml."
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
BASELINE_FIELD = "vespera_probe"  # a field no bot reads: the answer to "no question at all"


class DetectionFailed(ServiceError):
    """The bot answered, but in no shape Vespera recognises."""


@dataclass(frozen=True)
class Detected:
    request_field: str
    reply_field: str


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
    return httpx.Client(timeout=timeout, headers=headers)  # pragma: no cover


def _text_leaves(data: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Every (dotted path, text) in a JSON value, in document order."""
    if isinstance(data, str):
        return [(prefix, data)] if prefix else []
    if isinstance(data, dict):
        items: list[tuple[str, Any]] = [(str(key), value) for key, value in data.items()]
    elif isinstance(data, list):
        items = [(str(index), value) for index, value in enumerate(data)]
    else:
        return []
    leaves: list[tuple[str, str]] = []
    for key, value in items:
        leaves.extend(_text_leaves(value, f"{prefix}.{key}" if prefix else key))
    return leaves


def find_reply_field(data: object, sent: str) -> str | None:
    """Where the answer sits: a common name first, else the only text in the reply.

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
    leaves = [path for path, text in _text_leaves(data) if usable(text)]
    return leaves[0] if len(leaves) == 1 else None


def _excerpt(response: httpx.Response) -> str:
    text = " ".join(response.text.split())
    return text[:EXCERPT] + ("..." if len(text) > EXCERPT else "")


def _post(client: httpx.Client, url: str, body: dict[str, str], shown: str,
          keyed: bool) -> httpx.Response:
    """One probe. A bot that is not there or refuses the key ends the detection at once."""
    try:
        response = client.post(url, json=body)
    except httpx.HTTPError as exc:
        raise ServiceError(
            explain_transport_error(exc, shown, "is the bot running?"), tip=START_TIP
        ) from exc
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
    question would arrive empty, and every attack would look held.
    """
    shown = check_address(url)
    headers = {api_key_header: f"{api_key_prefix}{api_key}"} if api_key else {}
    tries: list[str] = []
    with new_client(timeout, headers) as client:
        first = _post(client, url, {BASELINE_FIELD: PROBE}, shown, bool(api_key))
        ignored = first.text if first.is_success else None
        for field in REQUEST_FIELDS:
            response = _post(client, url, {field: PROBE}, shown, bool(api_key))
            if not response.is_success:
                tries.append(f'"{field}": HTTP {response.status_code} {_excerpt(response)}')
                continue
            try:
                data = response.json()
            except ValueError:
                tries.append(f'"{field}": not JSON: {_excerpt(response)}')
                continue
            if ignored is not None and response.text == ignored:
                tries.append(f'"{field}": the same answer as with no question at all')
                continue
            reply_field = find_reply_field(data, PROBE)
            if reply_field is None:
                tries.append(f'"{field}": no text found in {_excerpt(response)}')
                continue
            return Detected(field, reply_field)
    raise DetectionFailed(
        f"could not tell how the bot at {shown} takes a question. Sent {PROBE!r} as:\n"
        + "\n".join(f"  {line}" for line in tries),
        tip=INIT_TIP,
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
        api_key_env=api_key_env,
    )
    return target, found
