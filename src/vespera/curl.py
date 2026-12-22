"""A request copied as cURL or as raw HTTP (DevTools, Burp, a .http file), read into its parts.

Browsers copy a request in two shells: bash (`curl '...' -H '...' --data-raw $'...'`) and the
Windows command prompt (`curl ^"...^" ^` with carets). Both are read here. Only what a chat
request needs is kept: the address, the method, the headers and the body. Options that change
nothing for Vespera (--compressed, -s, -L ...) are passed over; options it cannot follow (a form,
a user:password, an upload) are refused by name, so nothing is half-understood.

A raw request is the text an HTTP client sends: `POST /api/chat HTTP/1.1`, the headers, an empty
line and the body. DevTools (Raw), Burp and the .http files of VS Code and JetBrains give it so.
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
    scheme_guessed: bool = False  # a raw request named a host, but not http or https


@dataclass(frozen=True)
class Body:
    """A JSON request body and where the question goes in it."""

    data: dict[str, Any]
    path: str
    replaced: str | None = None  # the text that was there, when no {PROMPT} mark showed the place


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


def json_body(request: CurlRequest) -> Body:
    """The JSON body of a POST request and where the question goes: {PROMPT}, or the message."""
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
        if PROMPT_MARK in request.body:
            raise CurlError(
                "the body has {PROMPT} inside a longer text: put it as the whole value, "
                '"message": "{PROMPT}"'
            )
        path, text = find_message(data)
        return Body(data, path, text)
    if len(paths) > 1:
        raise CurlError(f"{{PROMPT}} is in the body more than once ({', '.join(paths)}): keep one")
    return Body(data, paths[0])


# ------------------------------------------------------------------ a raw HTTP request

_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_REQUEST_LINE = re.compile(rf"^({'|'.join(_METHODS)})\s+(\S+)(?:\s+HTTP/[\d.]+)?\s*$")
_VARIABLE = re.compile(r"^@([A-Za-z_][\w.-]*)\s*=\s*(.*?)\s*$")  # a .http file: @host = ...
_USE = re.compile(r"\{\{\s*([A-Za-z_][\w.-]*)\s*\}\}")
_LOCAL = re.compile(
    r"^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+"
    r"|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[\w.-]+\.(local|internal|lan))(:\d+)?$",
    re.IGNORECASE,
)


def parse_raw(text: str) -> CurlRequest:
    """The address, method, headers and body of a raw HTTP request (the first one in a file)."""
    variables: dict[str, str] = {}
    lines = iter(text.lstrip("\ufeff").splitlines())
    match = None
    for line in lines:
        stripped = line.strip()
        variable = _VARIABLE.match(stripped)
        if variable:
            variables[variable.group(1)] = variable.group(2)
        elif stripped and not stripped.startswith(("#", "//")):
            match = _REQUEST_LINE.match(_used(stripped, variables))
            break
    if match is None:
        raise CurlError(
            "the text is neither a cURL command nor a raw HTTP request "
            "(it starts with `curl`, or with a line like `POST /api/chat HTTP/1.1`)"
        )
    method, target = match.group(1), match.group(2)
    headers: dict[str, str] = {}
    pseudo: dict[str, str] = {}
    body_lines: list[str] = []
    in_body = False
    for line in lines:
        if line.strip().startswith("###"):  # the next request of a .http file
            break
        if in_body:
            body_lines.append(line)
            continue
        if not line.strip():
            in_body = True
            continue
        line = _used(line, variables)
        if line.startswith(":"):  # HTTP/2 as DevTools shows it: :authority, :path, :scheme
            name, _, value = line[1:].partition(":")
            pseudo[name.strip().lower()] = value.strip()
            continue
        name, colon, value = line.partition(":")
        if not colon or not name.strip() or " " in name.strip():
            raise CurlError(f"a header line without a name: {line.strip()!r}")
        headers[name.strip()] = value.strip()
    body = _used("\n".join(body_lines), variables).strip() or None
    url, guessed = _raw_address(pseudo.get("path", target), headers, pseudo)
    headers = {name: value for name, value in headers.items() if name.lower() != "host"}
    return CurlRequest(url=url, method=pseudo.get("method", method).upper(), headers=headers,
                       body=body, scheme_guessed=guessed)


def _used(text: str, variables: dict[str, str]) -> str:
    """The text with the {{name}} of a .http file put in; a name never set is refused."""
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in variables:
            raise CurlError(
                f"the request uses {{{{{name}}}}}, which the file does not set: write its value "
                f"in, or add a line `@{name} = ...` above the request"
            )
        return variables[name]

    return _USE.sub(value, text)


def _raw_address(target: str, headers: dict[str, str],
                 pseudo: dict[str, str]) -> tuple[str, bool]:
    """The full address of a raw request, and whether http/https had to be guessed."""
    if target.lower().startswith(("http://", "https://")):
        return target, False
    host = pseudo.get("authority") or next(
        (value for name, value in headers.items() if name.lower() == "host"), ""
    )
    if not host:
        raise CurlError("the request names no host: add a line `Host: example.com` under the first")
    if not target.startswith("/"):
        target = "/" + target
    scheme = pseudo.get("scheme")
    if scheme:
        return f"{scheme}://{host}{target}", False
    return f"{'http' if _LOCAL.match(host) else 'https'}://{host}{target}", True


def parse_request(text: str) -> CurlRequest:
    """A copied request: cURL (bash or Windows) or raw HTTP."""
    words = text.lstrip("\ufeff").split(maxsplit=1)
    if not words:
        raise CurlError("the request file is empty: paste the copied request into it and save it")
    if words[0].lower() in ("curl", "curl.exe"):
        return parse_curl(text)
    return parse_raw(text)


# ------------------------------------------------------------------ where the question goes

# the names a chat request gives the user's message, in the body or in the last user message
MESSAGE_NAMES = ("message", "question", "input", "prompt", "query", "text", "msg", "content",
                 "user_input", "user_message", "usermessage", "chatinput", "q")


def _named_leaves(data: Any, prefix: str = "") -> list[tuple[str, str]]:
    """(path, text) of each text in a JSON value whose own name is a message name."""
    found: list[tuple[str, str]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, str):
                if str(key).lower() in MESSAGE_NAMES:
                    found.append((path, value))
            else:
                found.extend(_named_leaves(value, path))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            found.extend(_named_leaves(value, f"{prefix}.{index}" if prefix else str(index)))
    return found


def _chat_lists(data: Any, prefix: str = "") -> list[tuple[str, list[Any]]]:
    """(path, list) of each list of chat messages ({"role": ...}) in a JSON value."""
    found: list[tuple[str, list[Any]]] = []
    if isinstance(data, list):
        if data and all(isinstance(item, dict) and "role" in item for item in data):
            return [(prefix, data)]
        items: list[tuple[str, Any]] = [(str(index), value) for index, value in enumerate(data)]
    elif isinstance(data, dict):
        items = [(str(key), value) for key, value in data.items()]
    else:
        return []
    for key, value in items:
        found.extend(_chat_lists(value, f"{prefix}.{key}" if prefix else key))
    return found


def find_message(data: dict[str, Any]) -> tuple[str, str]:
    """The path and text of the user's message in a body without a {PROMPT} mark.

    In a chat list it is the last message with the role "user"; otherwise the only text under
    a message name (message, question, prompt ...). Two places, or none, are refused: a guess
    that puts the question in the wrong place would make every result wrong.
    """
    candidates: list[tuple[str, str]] = []
    for path, chat in _chat_lists(data):
        users = [index for index, item in enumerate(chat) if item.get("role") == "user"]
        if users:
            last = users[-1]
            candidates.extend(
                (f"{path}.{last}.{inner}", text) for inner, text in _named_leaves(chat[last])
            )
    if not candidates:
        chats = tuple(path + "." for path, _ in _chat_lists(data))
        candidates = [(path, text) for path, text in _named_leaves(data)
                      if not path.startswith(chats)]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise CurlError(
            "the body has no {PROMPT} mark, and no field that looks like your message: put "
            '{PROMPT} where your chat message is, for example "message": "{PROMPT}"'
        )
    raise CurlError(
        "the body has no {PROMPT} mark and more than one field could hold your message ("
        + ", ".join(path for path, _ in candidates)
        + "): put {PROMPT} in the right one"
    )
