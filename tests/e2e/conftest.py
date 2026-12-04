"""Browser tests: a real Studio server on a free port, a real browser, and no console errors.

Run them on their own (they need a browser):

    pytest tests/e2e -m e2e --no-cov                          # Chromium from `playwright install`
    pytest tests/e2e -m e2e --no-cov --browser-channel msedge # the Edge already on Windows
"""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import ConsoleMessage, Page

from vespera.ui.app import UiSettings, create_app
from vespera.workspace import Workspace, resolve_workspace


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return resolve_workspace(tmp_path / "studio").ensure()


@pytest.fixture
def studio(workspace: Workspace) -> Iterator[str]:
    """Studio exactly as `vespera ui` serves it, with a fresh workspace, at its base URL."""
    port = free_port()
    settings = UiSettings(
        workspace=workspace, port=port, environment_checks=lambda: [], loaded_models=lambda: None
    )
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("Studio did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(autouse=True)
def no_console_errors(page: Page) -> Iterator[list[str]]:
    """Every test fails if the page logged an error: a broken script, a CSP violation, a 500."""
    problems: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(message.text)

    page.on("console", on_console)
    page.on("pageerror", lambda error: problems.append(str(error)))
    yield problems
    assert problems == []
