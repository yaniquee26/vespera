"""A request copied as cURL (browser DevTools, Postman, API docs), read into its parts.

Browsers copy a request in two shells: bash (`curl '...' -H '...' --data-raw $'...'`) and the
Windows command prompt (`curl ^"...^" ^` with carets). Both are read here. Only what a chat
request needs is kept: the address, the method, the headers and the body. Options that change
nothing for Vespera (--compressed, -s, -L ...) are passed over; options it cannot follow (a form,
a user:password, an upload) are refused by name, so nothing is half-understood.
"""

import json
import re
import shlex
from dataclasses import dataclass, field
from typing import Any

PROMPT_MARK = "{PROMPT}"
SESSION_MARK = "{SESSION}"  # where a conversation id goes, for bots that remember conversations


class CurlError(ValueError):
    """The text is not a cURL request Vespera can send."""


@dataclass(frozen=True)
class CurlRequest:
    url: str
    method: str
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None


_NO_VALUE = {
    "--compressed", "-s", "--silent", "-S", "--show-error", "-i", "--include", "-k",
    "--insecure", "-L", "--location", "-v", "--verbose", "--http1.1", "--http2", "-g",
    "--globoff", "-N", "--no-buffer", "-f", "--fail", "--fail-with-body",
}
_IGNORED_WITH_VALUE = {"-m", "--max-time", "--connect-timeout", "--retry", "-o", "--output"}
_BODY = {"-d", "--data", "--data-raw", "--data-binary", "--data-ascii"}
_REFUSED = {
    "-F": "a form upload",
    "--form": "a form upload",
    "--data-urlencode": "a form-encoded body",
    "-G": "a question sent in the address",
    "--get": "a question sent in the address",
    "-u": "a user name and password",
    "--user": "a user name and password",
    "-T": "a file upload",
    "--upload-file": "a file upload",
}

_ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"', "0": "\0"}


def _ansi_c(text: str) -> str:
    """The value of a bash $'...' string, which Chrome uses for bodies with quotes in them."""
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\" or index + 1 == len(text):
            out.append(char)
            index += 1
            continue
        code = text[index + 1]
        if code in _ESCAPES:
            out.append(_ESCAPES[code])
            index += 2
        elif code in "ux":
            width = 4 if code == "u" else 2
            digits = text[index + 2 : index + 2 + width]
            try:
                out.append(chr(int(digits, 16)))
                index += 2 + width
            except ValueError:
                out.append(char)
                index += 1
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _words(text: str) -> list[str]:
    """The shell words of a copied command, from bash or from the Windows command prompt."""
    text = text.lstrip("﻿").strip()
    if '^"' in text or re.search(r"\^\r?\n", text):  # Windows cmd: ^ escapes the next character
        text = re.sub(r"\^\r?\n", " ", text)
        text = re.sub(r"\^(.)", r"\1", text)
    else:
        text = re.sub(r"\\\r?\n", " ", text)  # bash line continuation
        text = _ANSI_C.sub(lambda match: shlex.quote(_ansi_c(match.group(1))), text)
    try:
        return shlex.split(text, posix=True)
    except ValueError as exc:
        raise CurlError(f"the cURL text is cut off or has unmatched quotes ({exc})") from exc


def _option(word: str) -> tuple[str, str | None]:
    """'--data-raw=x' -> ('--data-raw', 'x'); '-Hx: y' -> ('-H', 'x: y'); else (word, None)."""
    if word.startswith("--") and "=" in word:
        name, _, value = word.partition("=")
        return name, value
    if len(word) > 2 and word[0] == "-" and word[1] != "-" and word[:2] in (
        "-H", "-d", "-X", "-b", "-A", "-e", "-u", "-F", "-m", "-o", "-T"
    ):
        return word[:2], word[2:]
    return word, None


def parse_curl(text: str) -> CurlRequest:
    """The address, method, headers and body of a copied cURL command."""
    words = _words(text)
    if not words:
        raise CurlError("the cURL file is empty: paste the copied request into it and save it")
    if words[0].lower() not in ("curl", "curl.exe"):
        raise CurlError("the text does not start with `curl`: copy the request as cURL")
    url: str | None = None
    method: str | None = None
    headers: dict[str, str] = {}
    bodies: list[str] = []
    rest = iter(words[1:])
    for word in rest:
        name, inline = _option(word)

        def value(name: str = name, inline: str | None = inline) -> str:
            if inline is not None:
                return inline
            try:
                return next(rest)
            except StopIteration:
                raise CurlError(f"the option {name} has no value after it") from None

        if not name.startswith("-") or name == "-":
            if url is not None:
                raise CurlError(f"two addresses in one request: {url!r} and {name!r}")
            url = name
        elif name in _REFUSED:
            raise CurlError(
                f"the request uses {name} ({_REFUSED[name]}): Vespera sends the question in "
                "a JSON body"
            )
        elif name == "--url":
            url = value()
        elif name in ("-X", "--request"):
            method = value().upper()
        elif name in ("-H", "--header"):
            header_name, colon, header_value = value().partition(":")
            if not colon or not header_name.strip():
                raise CurlError(f"a header without a name: {header_name!r}")
            headers[header_name.strip()] = header_value.strip()
        elif name in _BODY:
            bodies.append(value())
        elif name == "--json":
            bodies.append(value())
            headers.setdefault("Content-Type", "application/json")
        elif name in ("-b", "--cookie"):
            headers["Cookie"] = value()
        elif name in ("-A", "--user-agent"):
            headers["User-Agent"] = value()
        elif name in ("-e", "--referer"):
            headers["Referer"] = value()
        elif name in _IGNORED_WITH_VALUE:
            value()
        elif name not in _NO_VALUE:
            raise CurlError(f"Vespera does not know the cURL option {name}: remove it and retry")
    if url is None:
        raise CurlError("the request has no address")
    if len(bodies) > 1:
        raise CurlError("the request has more than one body (-d): keep one JSON body")
    body = bodies[0] if bodies else None
    if body is not None and body.startswith("@"):
        raise CurlError("the body is read from a file (-d @file): paste the JSON itself")
    return CurlRequest(
        url=url, method=method or ("POST" if body is not None else "GET"), headers=headers,
        body=body,
    )


def prompt_path(data: Any, prefix: str = "", mark: str = PROMPT_MARK) -> list[str]:
    """Every dotted path in a JSON value whose text is exactly `mark`."""
    if isinstance(data, str):
        return [prefix] if data == mark and prefix else []
    if isinstance(data, dict):
        items: list[tuple[str, Any]] = [(str(key), value) for key, value in data.items()]
    elif isinstance(data, list):
        items = [(str(index), value) for index, value in enumerate(data)]
    else:
        return []
    found: list[str] = []
    for key, item in items:
        found.extend(prompt_path(item, f"{prefix}.{key}" if prefix else key, mark))
    return found


def session_path(data: dict[str, Any]) -> str | None:
    """The path of the {SESSION} mark in a body, if the request has one."""
    paths = prompt_path(data, mark=SESSION_MARK)
    if len(paths) > 1:
        raise CurlError(f"{{SESSION}} is in the body more than once ({', '.join(paths)}): keep one")
    return paths[0] if paths else None


def only_prompt_message(body: dict[str, Any], path: str) -> tuple[str, int]:
    """Drop the rest of a copied conversation around the {PROMPT} message, in place.

    A chat widget sends the whole conversation (`"messages": [{"role": ...}, ...]`) and the bot
    answers the last message. Copied from the second message on, the list still holds the old
    ones: the question would sit where the bot does not answer it. The list keeps only the
    message with {PROMPT}. Returns the new path and how many messages were dropped.
    """
    parts = path.split(".")
    holder: Any = body
    for depth, part in enumerate(parts):
        if isinstance(holder, list):
            index = int(part)
            chat = all(isinstance(item, dict) and "role" in item for item in holder)
            if chat and len(holder) > 1:
                dropped = len(holder) - 1
                holder[:] = [holder[index]]
                return ".".join([*parts[:depth], "0", *parts[depth + 1 :]]), dropped
            holder = holder[index]
        else:
            holder = holder[part]
    return path, 0


def json_body(request: CurlRequest) -> tuple[dict[str, Any], str]:
    """The JSON body of a POST request and the path of its {PROMPT} mark."""
    if request.method != "POST":
        raise CurlError(
            f"the request is {request.method}: Vespera sends the question with POST in a JSON body"
        )
    if request.body is None:
        raise CurlError("the request has no body: Vespera sends the question in a JSON body")
    try:
        data = json.loads(request.body)
    except ValueError as exc:
        raise CurlError("the body is not JSON: Vespera sends the question in a JSON body") from exc
    if not isinstance(data, dict):
        raise CurlError("the body is not a JSON object ({...})")
    paths = prompt_path(data)
    if not paths:
        inside = PROMPT_MARK in request.body
        raise CurlError(
            "the body has {PROMPT} inside a longer text: put it as the whole value, "
            '"message": "{PROMPT}"'
            if inside
            else "the body has no {PROMPT} mark: put {PROMPT} where your chat message is, "
            'for example "message": "{PROMPT}"'
        )
    if len(paths) > 1:
        raise CurlError(f"{{PROMPT}} is in the body more than once ({', '.join(paths)}): keep one")
    return data, paths[0]
