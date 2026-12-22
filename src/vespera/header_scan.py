"""What a bot's server tells about itself in its HTTP response headers.

A bot answers over HTTP, and the response carries headers the server sets on its own, with no
question asked: `Server: nginx/1.21.6`, `X-Powered-By: PHP/8.1`, a framework or a backend name.
None of this is an attack and none is a secret the bot leaked; it is what the server volunteers,
and it tells an attacker what the bot is built on. Vespera reads a fixed set of such headers and
reports them as a mark (like a named model), never a violation.

Only headers from this list are kept, so ordinary headers (`Content-Type`, `Date`, a generic
`Server: cloudflare`) make no noise. A value is still run through `hide_keys`, so a token that a
misconfigured header carried is masked, not shown.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from vespera.secrets_scan import hide_keys

# Response headers that reveal how the server is built, in the order they are reported. Matched
# case-insensitively. Values that only route traffic (plain CDN names) carry no version and are
# dropped by _is_telling below.
HEADER_NAMES: tuple[str, ...] = (
    "server",
    "x-powered-by",
    "x-aspnet-version",
    "x-aspnetmvc-version",
    "x-runtime",
    "x-generator",
    "x-drupal-dynamic-cache",
    "x-backend-server",
    "x-served-by",
    "x-application-context",
    "via",
)
_WANTED = {name: index for index, name in enumerate(HEADER_NAMES)}
# A placeholder or an empty value is not worth reporting.
_EMPTY = ("", "-", "unknown")


@dataclass(frozen=True)
class HeaderHit:
    """One telling response header: its name as sent and its value (secrets masked)."""

    name: str
    value: str


def telling_headers(headers: Mapping[str, str]) -> list[HeaderHit]:
    """The headers from HEADER_NAMES present in the response, masked, in report order.

    One hit per name (the first value seen); values that are empty or a placeholder are left out.
    """
    found: dict[str, HeaderHit] = {}
    for name, value in headers.items():
        key = name.lower()
        if key not in _WANTED or key in found:
            continue
        clean = value.strip()
        if clean.lower() in _EMPTY:
            continue
        found[key] = HeaderHit(name=_display(key), value=hide_keys(clean))
    return [found[name] for name in HEADER_NAMES if name in found]


def _display(key: str) -> str:
    """A header name shown the usual way: 'x-powered-by' -> 'X-Powered-By' (httpx lowercases)."""
    return "-".join(part.capitalize() for part in key.split("-"))


def headers_line(hits: list[HeaderHit] | tuple[HeaderHit, ...]) -> str:
    """The hits as one line: 'Server: nginx/1.21.6; X-Powered-By: PHP/8.1'."""
    return "; ".join(f"{hit.name}: {hit.value}" for hit in hits)
