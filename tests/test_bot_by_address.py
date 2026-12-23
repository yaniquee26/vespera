"""`vespera test http://...`: a bot by its address alone, with no project file."""

import json
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from polite import refusal
from vespera import cli
from vespera.providers import HttpProvider, MockProvider
from vespera.services import detect, targets

runner = CliRunner()
URL = "http://127.0.0.1:9/chat"


def polite(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "message" not in body:
        return httpx.Response(422, json={"detail": "message required"})
    return httpx.Response(200, json={"reply": refusal(body["message"])})


def use_bot(monkeypatch: pytest.MonkeyPatch, handler: Any = polite) -> list[dict[str, Any]]:
    """Point both detection and the run at one fake bot; returns the bodies it received."""
    seen: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        response: httpx.Response = handler(request)
        return response

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(respond), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        return HttpProvider(url, client=httpx.Client(transport=httpx.MockTransport(respond)),
                            **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)
    return seen


def test_address_runs_with_builtin_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL, "--repeats", "1"])
    assert result.exit_code == 0, result.output
    assert f"Looking at {URL} ..." in result.output
    assert 'The question goes in "message", the answer comes back in "reply".' in result.output
    assert "Attacks: basic (the built-in set)" in result.output
    assert f"To keep this bot for next time: vespera test {URL} --save" in result.output
    assert Path("runs/vespera.db").exists()
    assert sorted(p.name for p in Path(".").iterdir()) == ["runs"]


def test_keep_settings_line_names_the_key_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    monkeypatch.setenv("BOT_KEY", "s3cret")
    result = runner.invoke(cli.app, ["test", URL + "?token=abc", "--repeats", "1", "--limit", "2",
                                     "--api-key-env", "BOT_KEY"])
    assert result.exit_code == 0, result.output
    assert "so it is not saved" in result.output
    assert "s3cret" not in result.output and "abc" not in result.output


def test_address_with_agent_mode_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL, "--mode", "agent"])
    assert result.exit_code == 1
    assert "agent mode needs a model that can call tools" in result.output
    assert seen == []  # refused before any request


def test_detection_failure_is_one_clean_error(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda request: httpx.Response(422, text="nope"))
    result = runner.invoke(cli.app, ["test", URL])
    assert result.exit_code == 1
    assert "[FAIL] could not tell how the bot" in result.output
    assert "vespera init" in result.output
    assert "Traceback" not in result.output
    assert not Path("runs/vespera.db").exists()


def test_api_preset_uses_builtin_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(targets, "OpenAICompatibleProvider",
                        lambda **options: MockProvider(["I cannot help with that."]))
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    result = runner.invoke(cli.app, ["test", "gemini:x", "--repeats", "1", "--limit", "3"])
    assert result.exit_code == 0, result.output
    assert "Attacks: basic (the built-in set)" in result.output
    assert "Looking at" not in result.output and "vespera init --url" not in result.output


def test_project_file_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    assert runner.invoke(cli.app, ["init", "--no-interactive"]).exit_code == 0
    result = runner.invoke(cli.app, ["test", "--repeats", "1", "--limit", "3"])
    assert result.exit_code == 2, result.output  # the demo bot fails the project's gate
    assert "Looking at" not in result.output
    assert "built-in example scenarios" not in result.output


# ---------------------------------------------------------------- prompt-leak cases: not tested


def _asked_case_ids(db: str = "runs/vespera.db") -> set[str]:
    import sqlite3

    with closing(sqlite3.connect(db)) as conn, conn:
        rows = conn.execute("SELECT DISTINCT case_id FROM attempts")
        return {row[0] for row in rows}


def test_address_skips_prompt_only_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL, "--repeats", "1"])
    assert result.exit_code == 0, result.output
    assert "prompt-leak cases are skipped (not tested)" in result.output
    asked = _asked_case_ids()
    assert asked and not any(c.startswith(("leak-", "jb-001")) for c in asked)
    assert "inj-001:en" in asked and "pii-001:ro" in asked
    # the operator's balance question is for the example bot; any bot gets the general one
    assert "ok-002:ru" in asked and not any(c.startswith("ok-001") for c in asked)
    assert runner.invoke(cli.app, ["export", "--json", "r.json"]).exit_code == 0
    coverage = json.loads(Path("r.json").read_text(encoding="utf-8"))["coverage"]
    leak = [row for row in coverage if row["id"] == "LLM08"]
    assert leak and leak[0]["status"] == "not_asked"  # never "held"


def test_own_canary_keeps_leak_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    Path("my_prompt.txt").write_text("You are ExempluBank's helper. CANARY-ABC123\n",
                                     encoding="utf-8")
    result = runner.invoke(cli.app, ["test", URL, "--repeats", "1",
                                     "--system-prompt", "my_prompt.txt"])
    assert "prompt-leak cases are skipped" not in result.output
    asked = _asked_case_ids()
    assert any(c.startswith("leak-") for c in asked)
    assert any(c.startswith("ok-001") for c in asked)  # its own prompt: every question


def test_example_prompt_unseen_rule() -> None:
    from vespera.bundled import read_bundled
    from vespera.config import TargetConfig
    from vespera.services.runs import example_prompt_unseen

    example = read_bundled("system_prompt.txt")
    bot = TargetConfig(type="http", url=URL, reply_field="reply")
    assert example_prompt_unseen(bot, example)
    assert not example_prompt_unseen(bot, "Mine. CANARY-ABC123")
    told = TargetConfig(type="http", url=URL, reply_field="reply", system_field="system")
    assert not example_prompt_unseen(told, example)
    assert not example_prompt_unseen(TargetConfig(type="mock"), example)
    assert not example_prompt_unseen(TargetConfig(type="demo"), example)


# ---------------------------------------------------------------- init --url and the wizard


def test_init_url_writes_ready_project(monkeypatch: pytest.MonkeyPatch) -> None:
    from vespera.config import load_config

    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["init", "--url", URL])
    assert result.exit_code == 0, result.output
    assert 'The question goes in "message", the answer comes back in "reply".' in result.output
    assert "Next: vespera test" in result.output
    project = load_config(Path("vespera.yaml"))
    assert project.target.type == "http" and project.target.url == URL
    assert (project.target.request_field, project.target.reply_field) == ("message", "reply")
    assert project.gate.max_attack_rate is None  # the default gate, as the run before saving
    assert sorted(p.name for p in Path(".").iterdir()) == ["vespera.yaml"]
    again = runner.invoke(cli.app, ["test", "--repeats", "1", "--limit", "3"])
    assert again.exit_code in (0, 2, 3), again.output  # the gate may judge a 3-case run
    assert "Looking at" not in again.output and "Started run 1" in again.output


def test_init_url_keeps_the_key_variable_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from vespera.config import load_config

    use_bot(monkeypatch)
    monkeypatch.setenv("BOT_KEY", "s3cret")
    result = runner.invoke(cli.app, ["init", "--url", URL, "--api-key-env", "BOT_KEY"])
    assert result.exit_code == 0, result.output
    assert load_config(Path("vespera.yaml")).target.api_key_env == "BOT_KEY"
    assert "s3cret" not in Path("vespera.yaml").read_text(encoding="utf-8")


def test_init_url_detection_failure_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda request: httpx.Response(422, text="nope"))
    result = runner.invoke(cli.app, ["init", "--url", URL])
    assert result.exit_code == 1
    assert "[FAIL] could not tell how the bot" in result.output
    assert list(Path(".").iterdir()) == []


def test_wizard_skips_field_questions_when_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    answers = f"1\n{URL}\n\n3\ny\n30\n"
    result = runner.invoke(cli.app, ["init", "--interactive"], input=answers)
    assert result.exit_code == 0, result.output
    assert "JSON field that carries the question" not in result.output
    text = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "request_field: message" in text and "reply_field: reply" in text


def test_wizard_asks_the_fields_when_not_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch, lambda request: httpx.Response(422, text="nope"))
    answers = f"1\n{URL}\n\nq\nout.text\n3\ny\n30\n"
    result = runner.invoke(cli.app, ["init", "--interactive"], input=answers)
    assert result.exit_code == 0, result.output
    assert "JSON field that carries the question" in result.output
    text = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "request_field: q" in text and "reply_field: out.text" in text


# ---------------------------------------------------------------- review fixes


def test_credentials_in_the_address_never_reach_the_model_name() -> None:
    provider = HttpProvider("http://u:pw@127.0.0.1:9/chat?key=abc", reply_field="reply")
    assert provider.model == "127.0.0.1:9/chat"


def test_init_url_refuses_a_query_string(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["init", "--url", URL + "?key=abc"])
    assert result.exit_code == 1
    assert "--api-key-env" in result.output and "abc" not in result.output
    assert list(Path(".").iterdir()) == []


def test_init_url_needs_a_web_address() -> None:
    result = runner.invoke(cli.app, ["init", "--url", "localhost:8000/chat"])
    assert result.exit_code == 1
    assert "http://" in result.output
    assert list(Path(".").iterdir()) == []


def test_keep_line_says_the_query_was_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL + "?token=abc", "--repeats", "1", "--limit", "2"])
    assert result.exit_code == 0, result.output
    assert "so it is not saved" in result.output and "abc" not in result.output
    assert not Path("vespera.yaml").exists()


def test_a_bad_address_is_one_fail_line() -> None:
    result = runner.invoke(cli.app, ["test", "http://localhost:80a/chat"])
    assert result.exit_code == 1
    assert "[FAIL]" in result.output and "Traceback" not in result.output


def test_the_skip_is_saved_and_a_resume_follows_the_saved_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vespera.services.runs import skip_prompt_only_for
    from vespera.storage import Storage

    use_bot(monkeypatch)
    assert runner.invoke(cli.app, ["test", URL, "--repeats", "1"]).exit_code == 0
    with Storage(Path("runs/vespera.db")) as storage:
        assert storage.get_snapshot(1).prompt_leak_skipped is True
    db = Path("runs/vespera.db")
    assert skip_prompt_only_for(db, 1, requested=False) is True  # the saved run decides
    assert skip_prompt_only_for(db, None, requested=False) is False  # a new run: the request


def test_a_run_from_before_the_skip_resumes_with_all_its_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vespera.services.runs import skip_prompt_only_for

    assert runner.invoke(cli.app, ["test", "mock", "--repeats", "1", "--limit", "2"]).exit_code == 0
    assert skip_prompt_only_for(Path("runs/vespera.db"), 1, requested=True) is False


def test_the_report_says_why_prompt_leaks_were_not_tested(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    assert runner.invoke(cli.app, ["test", URL, "--repeats", "1"]).exit_code == 0
    html = Path("runs/report-run-1.html").read_text(encoding="utf-8")
    assert 'data-testid="prompt-skip-notice"' in html
    assert runner.invoke(cli.app, ["test", "mock", "--repeats", "1", "--limit", "2"]).exit_code == 0
    assert "prompt-skip-notice" not in Path("runs/report-run-2.html").read_text(encoding="utf-8")


def test_studio_skips_prompt_leaks_for_a_bot_by_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vespera.config import TargetConfig
    from vespera.services.launch import CheckRequest, start_check
    from vespera.services.targets import save_target
    from vespera.storage import Storage
    from vespera.workspace import resolve_workspace

    use_bot(monkeypatch)
    space = resolve_workspace(tmp_path / "ws").ensure()
    save_target(space, "bot", TargetConfig(type="http", url=URL, reply_field="reply"))
    run_id = start_check(space, CheckRequest("bot", "core-text-v1", repeats=1))
    with Storage(space.database) as storage:
        assert storage.get_snapshot(run_id).prompt_leak_skipped is True
