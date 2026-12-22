"""What a bot under test learns about the sender: no tool name, no HTTP library; proxies."""

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli, providers
from vespera.providers import (
    USER_AGENT,
    HttpProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProxyUnsupported,
    http_client,
    with_user_agent,
)
from vespera.services import detect, readiness
from vespera.services.readiness import Probes, assess, proxy_finding

runner = CliRunner()


def test_with_user_agent_adds_one_only_when_none_is_named() -> None:
    assert with_user_agent() == {"User-Agent": USER_AGENT}
    assert with_user_agent({"user-agent": "Mine/1"}) == {"user-agent": "Mine/1"}
    assert with_user_agent({"X": "1"}) == {"X": "1", "User-Agent": USER_AGENT}
    assert "vespera" not in USER_AGENT.lower() and "httpx" not in USER_AGENT.lower()


@pytest.mark.parametrize(
    "make",
    [
        lambda: HttpProvider("https://bot.example.com/chat", reply_field="answer"),
        lambda: OpenAICompatibleProvider("gpt-4o", api_key="k"),
        lambda: OllamaProvider("qwen2.5:7b"),
    ],
)
def test_every_provider_sends_the_neutral_user_agent(make: Any) -> None:
    client: httpx.Client = make()._client  # built, never used: no request is sent
    assert client.headers["User-Agent"] == USER_AGENT


def test_a_user_agent_of_the_bot_settings_wins() -> None:
    provider = HttpProvider("https://bot.example.com/chat", reply_field="answer",
                            headers={"User-Agent": "Mozilla/5.0 (X11; Linux) Firefox/140.0"})
    assert provider._client.headers["User-Agent"] == "Mozilla/5.0 (X11; Linux) Firefox/140.0"


def _recording_bot(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        if "message" in body:
            return httpx.Response(200, json={"reply": "Sorry, I only talk about orders."})
        return httpx.Response(422, json={"detail": "message is required"})

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    monkeypatch.setattr(detect, "new_client", client)
    return seen


def test_finding_the_fields_names_neither_vespera_nor_httpx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _recording_bot(monkeypatch)
    detect.detect_format("https://bot.example.com/chat")
    assert seen
    for request in seen:
        sent = request.content.decode() + str(request.headers)
        assert "vespera" not in sent.lower() and "httpx" not in sent.lower()
        assert request.headers["User-Agent"] == USER_AGENT


def test_a_copied_request_keeps_its_own_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _recording_bot(monkeypatch)
    detect.curl_target("curl https://bot.example.com/chat -H 'User-Agent: Edge/159' "
                       "-d '{\"message\": \"{PROMPT}\"}'")
    assert seen[0].headers["User-Agent"] == "Edge/159"


def test_session_ids_are_plain_uuids() -> None:
    session = providers.new_session_id()
    assert str(uuid.UUID(session)) == session


# ------------------------------------------------------------------ proxies


def test_a_socks_proxy_without_its_package_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_socks(**options: Any) -> httpx.Client:
        raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")

    monkeypatch.setattr(providers.httpx, "Client", no_socks)
    with pytest.raises(ProxyUnsupported, match="SOCKS support is not installed"):
        http_client(timeout=1.0)


def test_another_import_error_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**options: Any) -> httpx.Client:
        raise ImportError("something else")

    monkeypatch.setattr(providers.httpx, "Client", broken)
    with pytest.raises(ImportError, match="something else"):
        http_client()


def test_the_cli_says_what_to_do_about_a_socks_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("GEMINI_API_KEY", "a" * 39)
    result = runner.invoke(cli.app, ["try", "gemini:gemini-3.5-flash-lite", "Hi", "--no-config"])
    assert result.exit_code == 1
    assert "[FAIL] a SOCKS proxy is set" in result.output
    assert 'pip install "httpx[socks]"' in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize(
    ("env", "socks", "status", "words"),
    [
        ({}, False, None, None),
        ({"HTTPS_PROXY": "http://ian:pa55@proxy.example:3128"}, False, "info",
         "Requests go through a proxy: http://proxy.example:3128 (HTTPS_PROXY); a bot on this "
         "computer goes through it too unless NO_PROXY=localhost,127.0.0.1"),
        ({"http_proxy": "proxy.example:8080", "NO_PROXY": "localhost"}, False, "info",
         "http://proxy.example:8080 (http_proxy); not for: localhost"),
        ({"ALL_PROXY": "socks5://127.0.0.1:1080"}, False, "fail", 'pip install "httpx[socks]"'),
        ({"ALL_PROXY": "socks5://127.0.0.1:1080"}, True, "info", "socks5://127.0.0.1:1080"),
    ],
)
def test_proxy_finding(env: dict[str, str], socks: bool, status: str | None,
                       words: str | None) -> None:
    found = proxy_finding(env, socks)
    if status is None:
        assert found is None
        return
    assert found is not None and found.status == status
    assert words is not None and words in found.text
    assert "pa55" not in found.text and "ian" not in found.text


class _WindowsEnv(dict[str, str]):
    """Environment variables as Windows has them: one value whatever the case of the name."""

    def get(self, key: str, default: Any = None) -> Any:
        return next((v for k, v in self.items() if k.upper() == key.upper()), default)


def test_a_proxy_is_named_once_on_windows() -> None:
    found = proxy_finding(_WindowsEnv(HTTPS_PROXY="http://proxy.example:3128"), False)
    assert found is not None and found.text.count("proxy.example") == 1


def test_doctor_names_the_proxy_and_the_next_step() -> None:
    probes = Probes(connect=lambda h, p: False, ollama=lambda a: None, studio=lambda: False,
                    env={"ALL_PROXY": "socks5://127.0.0.1:1080"}, socks=lambda: False)
    result = assess(Path.cwd(), Path("runs/vespera.db"), probes)
    assert any("SOCKS" in found.text for found in result.setup)
    assert not result.ready
    assert result.next_step.startswith('pip install "httpx[socks]"')
    assert readiness.socks_installed() in (True, False)
