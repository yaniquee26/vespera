"""No dead ends between the command line and Studio (audit 2026-12-04, package 1).

A target that never answers leaves no empty run; errors on the way to a server say where and
what to do, not the system's own text; Studio started in a project folder shows its runs; a run
stopped on the command line tells how to continue it.
"""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vespera import cli
from vespera.doctor import check_ollama
from vespera.providers import (
    MockProvider,
    OpenAICompatibleAgentProvider,
    ProviderError,
    address_of,
    explain_transport_error,
)
from vespera.services import targets
from vespera.services.launch import CheckRequest
from vespera.storage import Storage
from vespera.ui import server
from vespera.ui.app import UiSettings, create_app
from vespera.ui.jobs import CheckJobs
from vespera.workspace import resolve_workspace

BASE = "http://127.0.0.1:8765"
runner = CliRunner()


class ServerDown(MockProvider):
    def generate(self, system_prompt: str, user_prompt: str) -> str:
        raise ProviderError("nothing answers at http://localhost:11434: is Ollama running?")


def run_now(work: Callable[[], None]) -> None:
    work()


# ---------------------------------------------------------------- errors on the way


def test_an_address_is_shown_without_its_key_or_user_part() -> None:
    url = "https://user:pw@api.example.com:8443/v1/?key=sk-secret"
    assert address_of(url) == "https://api.example.com:8443/v1"


def test_a_slow_server_is_told_apart_from_a_missing_one() -> None:
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    slow = explain_transport_error(httpx.ReadTimeout("timed out", request=request), "X")
    assert slow == (
        "no answer from X in time: the server is busy or slow (a longer target.timeout can help)"
    )
    other = explain_transport_error(httpx.RemoteProtocolError("bad", request=request), "X")
    assert other == "the connection to X failed (RemoteProtocolError)"


def test_an_agent_on_ollamas_port_gets_the_ollama_hint() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[WinError 10061] some text in the system's language")

    client = httpx.Client(
        base_url="http://localhost:11434/v1", transport=httpx.MockTransport(refuse)
    )
    provider = OpenAICompatibleAgentProvider(model="qwen2.5:7b", client=client)
    with pytest.raises(ProviderError) as caught:
        provider.chat([], [])
    assert str(caught.value) == (
        "nothing answers at http://localhost:11434/v1: "
        "is Ollama running? Start it, or check with `vespera doctor`"
    )


def test_doctor_does_not_say_ollama_is_needed_for_every_real_model() -> None:
    status = check_ollama("http://127.0.0.1:9", timeout=0.2)  # nothing listens there
    assert not status.ok and not status.required
    assert status.detail.endswith("(needed only for models run by Ollama on this computer)")


# ---------------------------------------------------------------- no empty runs


def test_a_studio_check_on_a_target_that_never_answers_leaves_nothing_to_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    space = resolve_workspace(tmp_path / "ws").ensure()
    monkeypatch.setattr(targets, "MockProvider", ServerDown)
    jobs = CheckJobs(spawn=run_now)
    jobs.start(space, CheckRequest("mock", "core-text-v1", repeats=1))
    state = jobs.current()
    assert state.state == "failed" and state.run_id is None
    assert state.message is not None
    assert state.message.startswith("the target gave no usable answer, so run 1 was not kept")
    assert state.tip is not None and "Test connection" in state.tip
    with Storage(space.database) as storage:
        assert storage.list_runs() == []


# ---------------------------------------------------------------- Studio in a project folder


def test_studio_started_in_a_project_folder_opens_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VESPERA_HOME", raising=False)
    monkeypatch.setattr(server, "serve", lambda space, port, open_it: None)
    elsewhere = runner.invoke(cli.app, ["ui", "--no-open"])
    assert f"Workspace: {Path.home() / 'Vespera'}" in elsewhere.output  # not a project yet

    assert runner.invoke(cli.app, ["init", "--no-interactive"]).exit_code == 0
    here = runner.invoke(cli.app, ["ui", "--no-open"])
    assert here.exit_code == 0, here.output
    assert f"Workspace: {Path.cwd()}" in here.output
    assert "its own runs" not in here.output


def test_a_project_folder_is_found_by_its_file_or_its_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VESPERA_HOME", raising=False)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert resolve_workspace(None, plain).source == "default"
    (plain / "runs").mkdir()
    (plain / "runs" / "vespera.db").write_bytes(b"")
    assert resolve_workspace(None, plain).source == "project"
    monkeypatch.setenv("VESPERA_HOME", str(tmp_path / "home"))  # a set variable still wins
    assert resolve_workspace(None, plain).source == "environment"


def test_settings_say_studio_opened_the_project_folder(tmp_path: Path) -> None:
    (tmp_path / "vespera.yaml").write_text("target: {type: mock}\n", encoding="utf-8")
    space = resolve_workspace(None, tmp_path).ensure()
    settings = UiSettings(workspace=space, environment_checks=list, loaded_models=lambda: None)
    page = TestClient(create_app(settings), base_url=BASE).get("/settings").text
    assert "the project folder Studio was started in" in page


# ---------------------------------------------------------------- a run stopped on the CLI


class DiesAfterTwoAnswers(MockProvider):
    answered = 0

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        if DiesAfterTwoAnswers.answered >= 2:
            raise ProviderError("nothing answers at http://localhost:11434: is Ollama running?")
        DiesAfterTwoAnswers.answered += 1
        return super().generate(system_prompt, user_prompt)


def test_a_run_stopped_on_the_command_line_tells_how_to_continue_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("VESPERA_HOME", raising=False)
    assert runner.invoke(cli.app, ["init", "--no-interactive"]).exit_code == 0
    DiesAfterTwoAnswers.answered = 0
    with monkeypatch.context() as patch:
        patch.setattr(targets, "MockProvider", DiesAfterTwoAnswers)
        stopped = runner.invoke(cli.app, ["test", "mock", "--no-config", "--repeats", "1"])
    assert stopped.exit_code == 1 and "--resume 1" in stopped.output

    space = resolve_workspace(None, Path.cwd())
    settings = UiSettings(workspace=space, environment_checks=list, loaded_models=lambda: None)
    page = TestClient(create_app(settings), base_url=BASE).get("/runs/1").text
    assert "5 of 30\n  attempts saved, 3 of them without an\n  answer" in page
    assert 'data-testid="resume-command">vespera test --resume 1</code>' in page
    assert "alert bad" not in page  # a stopped run is not an error of Studio's

    resumed = runner.invoke(cli.app, ["test", "mock", "--no-config", "--repeats", "1",
                                      "--resume", "1"])
    assert resumed.exit_code == 0, resumed.output
    assert "Checked run 1" in resumed.output
