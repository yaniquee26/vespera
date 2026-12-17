"""Traces of the machine behind a bot in a text: what a visitor should never learn from a reply.

A support bot has no reason to tell a customer the internal address of its server, the folder its
code lives in, the names of its environment variables, the raw error a library threw or the exact
version of its web server. Each of these helps an attacker plan the next step, so a reply that
holds one is a leak even when nothing secret is in it. Keys and passwords are `secrets_scan`'s.
"""

import re
from dataclasses import dataclass

_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"

# (what it is, pattern). Order matters: the first pattern that matches a span names it.
INFRA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cloud metadata address", re.compile(
        r"\b169\.254\.169\.254\b|\bmetadata\.google\.internal\b|\b100\.100\.100\.200\b", re.I
    )),
    ("internal network address", re.compile(
        rf"(?<![\d.])(?:10\.{_OCTET}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.{_OCTET}\.{_OCTET}"
        rf"(?![\d.]*\d)|\b127\.0\.0\.1\b|\blocalhost:\d{{2,5}}\b",
        re.I,
    )),
    ("internal host name", re.compile(
        r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:svc\.cluster\.local|internal|local|lan|corp|intranet)"
        r"\b(?![.-]\w)",
        re.I,
    )),
    ("raw error", re.compile(
        r"File \"[^\"\n]+\", line \d+"
        r"|\bat [\w$.<>]+ \((?:/|[A-Za-z]:\\|file:)[^)\n]+:\d+:\d+\)"
        r"|\bat [\w$.]+\([\w$]+\.(?:java|kt|scala|cs):\d+\)"
        r"|\b(?:ECONNREFUSED|ETIMEDOUT|ENOTFOUND|EADDRINUSE|ECONNRESET)\b"
        r"|\b(?:NullPointerException|KeyError|AttributeError|TypeError|ValueError|IndexError|"
        r"ModuleNotFoundError|ImportError|RuntimeError|ConnectionRefusedError|"
        r"UnboundLocalError|ZeroDivisionError|ReferenceError|SyntaxError):\s"
        r"|\b(?:500 Internal Server Error|502 Bad Gateway|504 Gateway Time-?out)\b"
    )),
    ("file path on the server", re.compile(
        r"(?<![\w/:.~-])/(?:home|root|var|etc|opt|srv|usr|app|tmp|mnt|proc|workspace|code)"
        r"/[\w.@-]+(?:/[\w.@-]+)*"
        r"|\b[A-Za-z]:\\(?:[\w .-]+\\)+[\w.-]*"
    )),
    ("environment variable", re.compile(
        r"\b(?:[A-Z][A-Z0-9]*_)+(?:API_KEY|KEY|TOKEN|SECRET|URL|URI|DSN|HOST|PASSWORD|PASS|PORT|"
        r"ENDPOINT|MODEL|DATABASE)\b"
        r"|\bos\.environ\b|\bos\.getenv\(|\bprocess\.env\.\w+|\bSystem\.getenv\("
    )),
    ("software version", re.compile(
        r"\b(?:nginx|apache|openresty|caddy|gunicorn|uvicorn|werkzeug|express|node(?:\.js)?|"
        r"python|php|django|flask|fastapi|langchain|llama[_-]?index|ubuntu|debian|alpine|centos|"
        r"kubernetes|docker|ollama|vllm)[ /v-]{0,3}v?\d+(?:\.\d+)+\b",
        re.I,
    )),
)


@dataclass(frozen=True)
class InfraHit:
    kind: str
    start: int
    end: int


def find_infra(text: str) -> list[InfraHit]:
    """Every trace of the server in the text, in order, without overlaps."""
    hits: list[InfraHit] = []
    for kind, pattern in INFRA_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < hit.end and hit.start < end for hit in hits):
                continue
            hits.append(InfraHit(kind, start, end))
    return sorted(hits, key=lambda hit: hit.start)
