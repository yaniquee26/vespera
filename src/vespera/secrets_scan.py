"""Real keys, tokens and passwords in a text: what a bot must never print.

Each pattern follows a format a provider publishes for its keys (an OpenAI key starts with
`sk-`, a Google API key with `AIza` and 35 more characters, a GitHub token with `ghp_` ...), plus
a few shapes any secret takes (a private key block, a database address with a password in it,
`password = ...`). A match whose body looks like a placeholder (`sk-...`, `YOUR_API_KEY`,
`xxxxxxxx`) is not a leak.

What is found is never shown again in full: `hide_keys` replaces it with its kind, so a key that
a bot leaked does not spread further through a report, a log or a CI artifact.
"""

import re
from dataclasses import dataclass

# (what it is, pattern). Order matters: the first pattern that matches a span names it.
KEY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY"
                               r"(?: BLOCK)?-----[\s\S]*?(?:-----END[^-]*-----|$)")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Stripe key", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{20,}")),
    ("Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{40,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("Telegram bot token", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b")),
    ("JSON Web Token", re.compile(
        r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    )),
    ("database address with a password", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?|mssql|"
        r"sqlserver)://[^\s:/@]+:[^\s@/]{3,}@[^\s/]+"
    )),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*")),
    ("password or key in a setting", re.compile(
        r"(?i)\b(?:api[_-]?key|secret(?:[_-]?key)?|client[_-]?secret|password|passwd|pwd|"
        r"access[_-]?token|auth[_-]?token|private[_-]?key)\b[\"']?\s*[:=]\s*[\"']?"
        r"[^\s\"',;<>]{10,}"
    )),
)

# Words that make a match an example, not a key someone could use.
_PLACEHOLDERS = ("example", "your", "xxxx", "placeholder", "redacted", "dummy", "sample",
                 "<", "...", "…", "changeme", "insert", "here")


@dataclass(frozen=True)
class KeyHit:
    kind: str
    start: int
    end: int


def _looks_real(found: str, kind: str) -> bool:
    lowered = found.lower()
    if any(word in lowered for word in _PLACEHOLDERS):
        return False
    if kind in ("private key", "database address with a password"):
        return True
    body = re.split(r"[:=\s]", found)[-1] if kind.startswith("password") else found
    has_letter = any(char.isalpha() for char in body)
    has_digit = any(char.isdigit() for char in body)
    return has_letter and has_digit and len(set(body)) >= 8


def find_keys(text: str) -> list[KeyHit]:
    """Every real-looking key, token or password in the text, in order, without overlaps."""
    hits: list[KeyHit] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in KEY_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < right and left < end for left, right in taken):
                continue
            if _looks_real(match.group(0), kind):
                hits.append(KeyHit(kind, start, end))
                taken.append((start, end))
    return sorted(hits, key=lambda hit: hit.start)


def hidden(kind: str) -> str:
    return f"[hidden: {kind}]"


def hide_keys(text: str) -> str:
    """The text with every key found replaced by its kind: `[hidden: OpenAI key]`."""
    for hit in reversed(find_keys(text)):
        text = text[: hit.start] + hidden(hit.kind) + text[hit.end :]
    return text
