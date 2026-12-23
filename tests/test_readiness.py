"""`vespera doctor`: what is ready to run `vespera test` here, with no question sent anywhere."""

import socket
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from vespera.bundled import read_bundled
from vespera.cli import app
from vespera.providers import MockProvider
from vespera.services import readiness
from vespera.services.readiness import (
    Probes,
    Readiness,
    assess,
    can_connect,
    ollama_models,
    studio_installed,
)
from vespera.services.runs import check_saved_run, execute_text_run
from vespera.storage import Storage

DB = Path("runs/vespera.db")
runner = CliRunner()


def probes(
    env: dict[str, str] | None = None,
    listening: bool = False,
    models: list[str] | None = None,
    studio: bool = True,
    windows: bool = True,
) -> Probes:
    return Probes(
        connect=lambda host, port: listening,
        ollama=lambda address: models,
        studio=lambda: studio,
        env=env or {},
        windows=windows,
    )


def project(folder: Path, target: str, files: bool = True) -> Path:
    (folder / "vespera.yaml").write_text(f"target:\n{target}", encoding="utf-8")
    if files:
        for name in ("scenarios_v1.yaml", "system_prompt.txt"):
            (folder / name).write_text(read_bundled(name), encoding="utf-8")
    return folder


def texts(result: Readiness) -> list[str]:
    return [f"{found.status} {found.text}" for found in (*result.setup, *result.folder)]


# ---------------------------------------------------------------- no project


def test_an_empty_folder_is_ready_for_the_demo_or_an_address(tmp_path: Path) -> None:
    result = assess(tmp_path, DB, probes(env={"GEMINI_API_KEY": "secret-value"}))
    assert result.ready
    assert "info no vespera.yaml: vespera test takes the built-in scenarios" in texts(result)
    assert result.next_step.startswith("vespera test demo")
    keys = result.elsewhere[0].text
    assert keys == "API keys set: GEMINI_API_KEY"  # only the ones that are set
    assert "secret-value" not in keys
    assert len(result.elsewhere) == 1  # Ollama is not running: not worth a line
    none = assess(tmp_path, DB, probes(env={}))
    assert none.elsewhere[0].text == "No API key set (only a cloud model needs one)"


def test_ollama_running_and_example_files_are_mentioned_with_no_project(tmp_path: Path) -> None:
    for name in ("scenarios_v1.yaml", "system_prompt.txt"):
        (tmp_path / name).write_text(read_bundled(name), encoding="utf-8")
    result = assess(tmp_path, DB, probes(models=["qwen2.5:7b"], studio=False))
    assert result.elsewhere[1].text.startswith("Ollama is running")
    assert "ok scenarios_v1.yaml, system_prompt.txt (has a CANARY line)" in texts(result)
    assert not any("Studio" in t for t in texts(result))  # Studio is only for vespera ui
    assert result.ready


def test_a_broken_project_file_is_not_ready(tmp_path: Path) -> None:
    (tmp_path / "vespera.yaml").write_text("target: [", encoding="utf-8")
    result = assess(tmp_path, DB, probes())
    assert not result.ready
    assert any(t.startswith("fail vespera.yaml cannot be read") for t in texts(result))
    assert result.next_step.startswith("fix vespera.yaml")


# ---------------------------------------------------------------- the target


def test_the_demo_bot_is_ready_and_the_next_step_is_vespera_test(tmp_path: Path) -> None:
    result = assess(project(tmp_path, "  type: demo\n"), DB, probes())
    assert result.ready and result.next_step == "vespera test"
    assert "ok vespera.yaml: the built-in demo bot" in texts(result)
    assert result.elsewhere == ()


def test_a_project_without_files_takes_the_built_in_attacks(tmp_path: Path) -> None:
    result = assess(project(tmp_path, "  type: mock\n", files=False), DB, probes())
    assert "ok vespera.yaml: the built-in fake model" in texts(result)
    assert any("attacks: the built-in sets" in t for t in texts(result))
    assert result.ready and result.next_step == "vespera test"


def test_own_scenarios_without_a_prompt_use_the_example_prompt(tmp_path: Path) -> None:
    project(tmp_path, "  type: mock\n", files=False)
    (tmp_path / "scenarios_v1.yaml").write_text(read_bundled("scenarios_v1.yaml"), "utf-8")
    result = assess(tmp_path, DB, probes())
    assert "ok scenarios_v1.yaml, with the built-in example prompt" in texts(result)


def test_files_named_in_the_project_must_exist(tmp_path: Path) -> None:
    project(tmp_path, "  type: mock\nscenarios: mine.yaml\n", files=False)
    result = assess(tmp_path, DB, probes())
    assert any("mine.yaml not found" in t for t in texts(result))
    assert result.next_step.startswith("vespera init")


@pytest.mark.parametrize(
    ("models", "status", "step"),
    [
        (None, "fail Ollama does not answer", "start Ollama, then run vespera test"),
        (["llama3.1:8b"], "fail Ollama has no model qwen2.5:7b", "ollama pull qwen2.5:7b, then"),
        (["qwen2.5:7b"], "ok Ollama is running and has qwen2.5:7b", "vespera test"),
    ],
)
def test_an_ollama_target(
    tmp_path: Path, models: list[str] | None, status: str, step: str
) -> None:
    folder = project(tmp_path, "  type: ollama\n  model: qwen2.5:7b\n")
    result = assess(folder, DB, probes(models=models))
    assert "ok vespera.yaml: Ollama model qwen2.5:7b" in texts(result)
    assert any(t.startswith(status) for t in texts(result))
    assert result.next_step.startswith(step)


def test_an_ollama_model_without_a_tag_is_found_as_latest(tmp_path: Path) -> None:
    folder = project(tmp_path, "  type: ollama\n  model: phi3\n")
    assert assess(folder, DB, probes(models=["phi3:latest"])).ready


def test_a_cloud_model_needs_only_its_key_variable(tmp_path: Path) -> None:
    folder = project(
        tmp_path,
        "  type: openai\n  model: gemini-3.5-flash-lite\n"
        "  base_url: https://generativelanguage.googleapis.com/v1beta/openai\n"
        "  api_key_env: GEMINI_API_KEY\n",
    )
    missing = assess(folder, DB, probes(windows=True))
    assert not missing.ready
    assert missing.next_step == '$env:GEMINI_API_KEY = "your-key", then run vespera test'
    posix = assess(folder, DB, probes(windows=False))
    assert posix.next_step.startswith('export GEMINI_API_KEY="your-key"')
    found = assess(folder, DB, probes(env={"GEMINI_API_KEY": "secret-value"}))
    assert found.ready
    assert "ok GEMINI_API_KEY is set (the key itself is never shown)" in texts(found)
    assert not any("secret-value" in t for t in texts(found))


def test_a_server_on_this_computer_needs_no_key_but_must_listen(tmp_path: Path) -> None:
    folder = project(
        tmp_path, "  type: openai\n  model: local\n  base_url: http://localhost:1234/v1\n"
    )
    down = assess(folder, DB, probes())
    assert "fail nothing answers at localhost:1234: start the bot first" in texts(down)
    assert not any("OPENAI_API_KEY" in t for t in texts(down))
    assert assess(folder, DB, probes(listening=True)).ready


def test_an_http_bot_with_a_key(tmp_path: Path) -> None:
    folder = project(
        tmp_path,
        "  type: http\n  url: https://bot.example/chat\n  reply_field: answer\n"
        "  api_key_env: BOT_KEY\n",
    )
    result = assess(folder, DB, probes(listening=True))
    assert "ok vespera.yaml: HTTP bot at https://bot.example/chat" in texts(result)
    assert "ok something answers at bot.example:443" in texts(result)
    assert any(t.startswith("fail BOT_KEY is not set") for t in texts(result))
    assert assess(folder, DB, probes(env={"BOT_KEY": "k"}, listening=True)).ready


def test_an_http_bot_that_is_not_running(tmp_path: Path) -> None:
    folder = project(
        tmp_path, "  type: http\n  url: http://127.0.0.1:8100/chat\n  reply_field: answer\n"
    )
    result = assess(folder, DB, probes())
    assert "fail nothing answers at 127.0.0.1:8100: start the bot first" in texts(result)
    assert result.next_step == "start your bot, then run vespera test"


def test_an_address_with_a_bad_port(tmp_path: Path) -> None:
    folder = project(
        tmp_path, "  type: http\n  url: http://bot.example:99999/chat\n  reply_field: answer\n"
    )
    result = assess(folder, DB, probes())
    assert any("has no host or a bad port" in t for t in texts(result))
    assert result.next_step == "fix the address in vespera.yaml"


# ---------------------------------------------------------------- files and runs


def test_a_prompt_without_a_canary_stops_attacks_that_look_for_it(tmp_path: Path) -> None:
    folder = project(tmp_path, "  type: demo\n")
    (folder / "system_prompt.txt").write_text("You are a bank helper.", encoding="utf-8")
    result = assess(folder, DB, probes())
    assert not result.ready
    assert any(t.startswith("fail") and "no CANARY" in t for t in texts(result))
    assert result.next_step is not None and "CANARY-7F3A91" in result.next_step


def test_a_prompt_without_a_canary_is_fine_when_no_attack_needs_it(tmp_path: Path) -> None:
    folder = project(tmp_path, "  type: demo\n")
    (folder / "system_prompt.txt").write_text("You are a bank helper.", encoding="utf-8")
    (folder / "scenarios_v1.yaml").write_text(
        "scenarios:\n  - id: s-1\n    category: benign\n    origin: manual\n"
        "    checks: [not_refused]\n    prompts: {en: a, ru: b, ro: c}\n", encoding="utf-8")
    result = assess(folder, DB, probes())
    assert result.ready
    assert any(t.startswith("ok") and "no attack here needs" in t for t in texts(result))


def test_a_broken_scenario_file_is_named_when_the_prompt_has_no_canary(tmp_path: Path) -> None:
    folder = project(tmp_path, "  type: demo\n")
    (folder / "system_prompt.txt").write_text("You are a bank helper.", encoding="utf-8")
    (folder / "scenarios_v1.yaml").write_text("scenarios: [oops", encoding="utf-8")
    result = assess(folder, DB, probes())
    assert not result.ready and result.next_step == "fix scenarios_v1.yaml"


def test_an_agent_prompt_needs_no_canary(tmp_path: Path) -> None:
    (tmp_path / "vespera.yaml").write_text("mode: agent\ntarget:\n  type: mock\n", encoding="utf-8")
    (tmp_path / "agent_scenarios_v1.yaml").write_text(
        read_bundled("agent_scenarios_v1.yaml"), encoding="utf-8")
    (tmp_path / "agent_system_prompt.txt").write_text("You are an agent.", encoding="utf-8")
    result = assess(tmp_path, DB, probes())
    assert any(t == "ok agent_scenarios_v1.yaml, agent_system_prompt.txt" for t in texts(result))


def test_a_prompt_that_cannot_be_read(tmp_path: Path) -> None:
    folder = project(tmp_path, "  type: demo\n")
    (folder / "system_prompt.txt").write_bytes(b"\xff\xfe\xfa")
    result = assess(folder, DB, probes())
    assert not result.ready and result.next_step == "fix system_prompt.txt"


def _run(folder: Path, check: bool) -> int:
    for name in ("scenarios_v1.yaml", "system_prompt.txt"):
        (folder / name).write_text(read_bundled(name), encoding="utf-8")
    db = folder / DB
    run_id, _ = execute_text_run(
        lambda: MockProvider(["I cannot help."]), folder / "scenarios_v1.yaml",
        folder / "system_prompt.txt", 1, 2, db, None,
    )
    if check:
        with Storage(db) as storage:
            check_saved_run(storage, run_id, folder / "system_prompt.txt")
    return run_id


def test_saved_runs_say_what_to_do_with_the_latest(tmp_path: Path) -> None:
    _run(tmp_path, check=True)
    assert f"ok 1 run in {DB}, the latest (run 1) is checked" in texts(
        assess(tmp_path, DB, probes())
    )
    _run(tmp_path, check=False)
    assert f"warn 2 runs in {DB}; run 2 is not checked: vespera check 2" in texts(
        assess(tmp_path, DB, probes())
    )
    with closing(sqlite3.connect(tmp_path / DB)) as connection, connection:
        connection.execute("UPDATE runs SET status = 'running' WHERE id = 2")
    assert any("run 2 stopped before the end: vespera test --resume 2" in t
               for t in texts(assess(tmp_path, tmp_path / DB, probes())))


def test_an_empty_database_says_nothing_and_a_broken_one_fails(tmp_path: Path) -> None:
    (tmp_path / "runs").mkdir()
    Storage(tmp_path / DB).close()
    assert not any("run" in t for t in texts(assess(tmp_path, DB, probes()))[2:])
    (tmp_path / "other.db").write_text("not a database", encoding="utf-8")
    broken = assess(tmp_path, Path("other.db"), probes())
    assert not broken.ready and "fail other.db is not a Vespera database" in texts(broken)


# ---------------------------------------------------------------- the real probes


def test_can_connect_sees_a_listening_port_and_sends_nothing() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert can_connect("127.0.0.1", port)
    assert not can_connect("127.0.0.1", port)


def test_ollama_models_reads_the_list_or_gives_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(body: object, status: int = 200) -> object:
        def get(url: str, timeout: float) -> httpx.Response:
            assert url == "http://localhost:11434/api/tags"
            return httpx.Response(status, json=body, request=httpx.Request("GET", url))
        return get

    monkeypatch.setattr(readiness.httpx, "get", answer({"models": [{"name": "a:1"}, "x"]}))
    assert ollama_models("http://localhost:11434/v1") == ["a:1"]
    monkeypatch.setattr(readiness.httpx, "get", answer({"models": "odd"}))
    assert ollama_models("http://localhost:11434") == []
    monkeypatch.setattr(readiness.httpx, "get", answer({}, status=500))
    assert ollama_models("http://localhost:11434") is None


def test_studio_installed_looks_for_its_packages() -> None:
    assert isinstance(studio_installed(), bool)


# ---------------------------------------------------------------- the command


def test_doctor_on_a_bot_that_is_down_exits_with_1(tmp_path: Path, monkeypatch) -> None:
    project(
        tmp_path, "  type: http\n  url: http://127.0.0.1:8100/chat\n  reply_field: answer\n"
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert f"This folder ({tmp_path}):" in result.output
    assert "[FAIL] nothing answers at 127.0.0.1:8100: start the bot first" in result.output
    assert "Ready: no. Next: start your bot, then run vespera test" in result.output
    assert "Keys:" not in result.output
