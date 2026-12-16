"""Every test starts in an empty folder.

Vespera reads `vespera.yaml` from the current folder. Without this, a stray project file in the
repository root (for example one made by `vespera init` while trying the tool) would silently
change what the command-line tests do. Tests that need files give their paths explicitly or
change folder themselves.
"""

import pytest

try:
    import playwright  # noqa: F401
except ImportError:  # the browser tests need the `e2e` extra; without it they are not collected
    collect_ignore = ["e2e"]


@pytest.fixture(autouse=True)
def _empty_working_folder(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))


@pytest.fixture(autouse=True)
def _no_network_in_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding a bot's fields never reaches the network in tests: nothing answers, unless a test
    puts its own fake bot in place."""
    import httpx

    from vespera.services import detect

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network in tests", request=request)

    monkeypatch.setattr(
        detect, "new_client",
        lambda timeout, headers: httpx.Client(transport=httpx.MockTransport(refuse)),
    )


@pytest.fixture(autouse=True)
def _no_network_in_doctor(monkeypatch: pytest.MonkeyPatch) -> None:
    """`vespera doctor` finds nothing listening and no Ollama in tests, unless a test says so."""
    from vespera.services import readiness

    monkeypatch.setattr(readiness, "can_connect", lambda host, port: False)
    monkeypatch.setattr(readiness, "ollama_models", lambda address: None)
