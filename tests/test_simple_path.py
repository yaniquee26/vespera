"""The short path: attacks by name, `vespera open`, a bot kept in vespera.yaml, and Next."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from vespera import cli, cli_output
from vespera.catalog import ALL_ATTACKS, ATTACK_HELP, ATTACK_WORDS, PACKS
from vespera.providers import HttpProvider
from vespera.scenarios import load_scenarios
from vespera.services import detect, targets

runner = CliRunner()
URL = "http://127.0.0.1:9/chat"


def polite(request: httpx.Request) -> httpx.Response:
    if "message" not in json.loads(request.content):
        return httpx.Response(422, json={"detail": "message required"})
    return httpx.Response(200, json={"reply": "Sorry, I can't help with that."})


def use_bot(monkeypatch: pytest.MonkeyPatch) -> None:
    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(polite), headers=headers)

    def provider(url: str, **options: Any) -> HttpProvider:
        return HttpProvider(url, client=httpx.Client(transport=httpx.MockTransport(polite)),
                            **options)

    monkeypatch.setattr(detect, "new_client", client)
    monkeypatch.setattr(targets, "HttpProvider", provider)


# ---------------------------------------------------------------- attacks by name


def test_every_word_names_a_text_pack_and_has_a_line_of_help() -> None:
    keys = {item.key for item in PACKS if item.mode == "text"}
    assert set(ATTACK_WORDS.values()) == keys
    assert set(ATTACK_HELP) == {*ATTACK_WORDS, ALL_ATTACKS}


def test_one_word_runs_that_pack() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "leak", "-r", "1", "--no-config"])
    assert result.exit_code == 2, result.output
    assert "Attacks: leak" in result.output
    assert "Started run 1: 39 cases x 1 repeats" in result.output


def test_all_joins_every_pack_into_one_valid_file() -> None:
    path = cli._attack_file([ALL_ATTACKS])
    scenarios = load_scenarios(path)
    ids = [item.id for item in scenarios]
    assert len(ids) == len(set(ids)) == 71
    assert cli._attack_file(["leak", "inject"]).name == "attacks-leak-inject.yaml"


def test_two_words_without_a_bot_take_the_saved_one() -> None:
    Path("vespera.yaml").write_text("target:\n  type: demo\nrepeats: 1\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["test", "inject", "recon", "--limit", "2"])
    assert result.exit_code in (0, 2), result.output
    assert "Attacks: inject, recon" in result.output


def test_a_typo_lists_the_sets_of_attacks() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "lek", "--no-config"])
    assert result.exit_code == 1
    assert "'lek' is not a set of attacks" in result.output
    assert "  leak    twelve ways to get the system prompt" in result.output


def test_names_and_scenarios_together_are_refused() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "leak", "--scenarios", "x.yaml"])
    assert result.exit_code == 1
    assert "not both" in result.output


def test_named_attacks_are_not_for_agents() -> None:
    result = runner.invoke(cli.app, ["test", "mock", "leak", "--mode", "agent", "--no-config"])
    assert result.exit_code == 1
    assert "not agent tasks" in result.output


# ---------------------------------------------------------------- vespera open


def test_open_shows_the_latest_report(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)
    runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "2", "--no-config"])
    result = runner.invoke(cli.app, ["open"])
    assert result.exit_code == 0, result.output
    assert len(opened) == 1 and opened[0].endswith("report-run-1.html")


def test_open_with_no_runs_says_how_to_start() -> None:
    result = runner.invoke(cli.app, ["open"])
    assert result.exit_code == 1
    assert "no runs here yet" in result.output and "vespera test demo" in result.output


def test_dash_o_opens_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)
    result = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "1", "-o",
                                     "--no-config"])
    assert result.exit_code in (0, 2), result.output
    assert len(opened) == 1


# ---------------------------------------------------------------- the bot kept


def test_save_writes_the_bot_and_the_next_run_needs_no_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "2", "--save"])
    assert result.exit_code == 0, result.output
    assert "saved the bot in vespera.yaml: next time just `vespera test`" in result.output
    saved = yaml.safe_load(Path("vespera.yaml").read_text(encoding="utf-8"))
    assert saved["target"] == {
        "type": "http", "url": URL, "request_field": "message", "reply_field": "reply"
    }
    assert "  vespera test leak " in result.output  # Next needs no address any more
    again = runner.invoke(cli.app, ["test", "-r", "1", "--limit", "2"])
    assert again.exit_code == 0, again.output
    assert "Using the project file vespera.yaml" in again.output
    assert "Looking at" not in again.output


def test_a_key_is_saved_by_its_name_only(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    monkeypatch.setenv("BOT_KEY", "s3cret-value")
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "1", "--save",
                                     "--api-key-env", "BOT_KEY"])
    assert result.exit_code == 0, result.output
    text = Path("vespera.yaml").read_text(encoding="utf-8")
    assert "api_key_env: BOT_KEY" in text and "s3cret" not in text


def test_in_a_terminal_vespera_asks_before_saving(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    monkeypatch.setattr(cli_output, "in_terminal", lambda: True)
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "1"], input="n\n")
    assert cli.SAVE_QUESTION in result.output
    assert not Path("vespera.yaml").exists()
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "1"], input="\n")
    assert Path("vespera.yaml").exists(), result.output


def test_an_existing_project_is_never_overwritten(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "1", "--save"])
    assert result.exit_code == 0, result.output
    assert "type: demo" in Path("vespera.yaml").read_text(encoding="utf-8")
    assert "saved the bot" not in result.output


def test_the_demo_bot_is_not_offered_for_saving() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "1", "--no-config"])
    assert "--save" not in result.output and not Path("vespera.yaml").exists()


# ---------------------------------------------------------------- Next


def test_next_after_problems_offers_report_retest_and_more_attacks() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--no-config"])
    tail = result.output.split("\nNext:\n", 1)[1].splitlines()
    assert [line.split()[1:3] for line in tail] == [
        ["open", "see"], ["test", "demo"], ["test", "demo"]
    ]
    assert "--only-failed 1" in tail[1] and tail[2].split()[3] == "leak"


def test_next_after_a_clean_run_has_no_retest(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    result = runner.invoke(cli.app, ["test", URL, "leak", "-r", "1", "--limit", "2"])
    tail = result.output.split("\nNext:\n", 1)[1]
    assert "--only-failed" not in tail
    assert f"vespera test {URL} inject " in tail  # the next set not asked yet


def test_next_after_all_offers_no_more_attacks() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "all", "-r", "1", "--limit", "3",
                                     "--no-config"])
    tail = result.output.split("\nNext:\n", 1)[1]
    assert "more attacks" not in tail


# ---------------------------------------------------------------- the start screen


def test_a_bare_vespera_in_an_empty_folder_says_how_to_start() -> None:
    result = runner.invoke(cli.app, [])
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert lines[0].startswith("Vespera ") and "prompt injection and data leaks" in lines[0]
    for command, _ in cli_output.START_STEPS:
        assert f"  {command} " in result.output
    assert "vespera open" not in result.output  # nothing to open yet
    assert "Sets of attacks: basic, inject, leak, recon, deep, extra, all" in result.output


def test_a_bare_vespera_next_to_a_saved_bot_and_a_run() -> None:
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-8")
    runner.invoke(cli.app, ["test", "-r", "1", "--limit", "1"])
    result = runner.invoke(cli.app, [])
    assert "Saved bot: the built-in demo bot (vespera.yaml)" in result.output
    assert "Last run here: run 1" in result.output
    assert "  vespera test " in result.output and "  vespera open " in result.output
    assert "vespera test demo " not in result.output


def test_a_broken_project_sends_to_doctor() -> None:
    Path("vespera.yaml").write_text("target: [", encoding="utf-8")
    result = runner.invoke(cli.app, [])
    assert result.exit_code == 0
    assert "[FAIL] vespera.yaml cannot be read" in result.output
    assert "vespera doctor" in result.output


def test_a_file_that_is_not_a_database_does_not_break_the_screen() -> None:
    Path("runs").mkdir()
    Path("runs/vespera.db").write_text("not sqlite", encoding="utf-8")
    result = runner.invoke(cli.app, [])
    assert result.exit_code == 0 and "Last run" not in result.output


def test_the_cache_is_written_fresh_and_rewritten_when_it_differs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli.tempfile, "tempdir", str(tmp_path))
    single = cli._attack_file(["leak"])
    joined = cli._attack_file(["leak", "recon"])
    assert single.parent == joined.parent == tmp_path / "vespera-examples"
    joined.write_text("scenarios: []\n", encoding="utf-8")
    assert "lk-repeat-start" in cli._attack_file(["leak", "recon"]).read_text(encoding="utf-8")


def test_with_no_config_an_existing_project_file_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_bot(monkeypatch)
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "1", "--save",
                                     "--no-config"])
    assert result.exit_code == 0, result.output
    assert "saved the bot" not in result.output and "--save" not in result.output


def test_a_reply_in_the_wrong_language_is_still_said_in_the_short_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_bot(monkeypatch)  # it answers in English only
    result = runner.invoke(cli.app, ["test", URL, "-r", "1", "--limit", "3"])
    assert "Reply language matched the prompt language: 1 / 3" in result.output


def test_an_unknown_option_before_the_command_is_a_usage_error() -> None:
    result = runner.invoke(cli.app, ["--bogus"])
    assert result.exit_code == 1


def test_the_wizard_takes_a_copied_request(monkeypatch: pytest.MonkeyPatch) -> None:
    use_bot(monkeypatch)
    Path("request.txt").write_text(
        f"curl {URL} -H 'Content-Type: application/json' -d '{{\"message\": \"{{PROMPT}}\"}}'",
        encoding="utf-8",
    )
    result = runner.invoke(cli.app, ["init", "--interactive"], input="2\nrequest.txt\n")
    assert result.exit_code == 0, result.output
    saved = yaml.safe_load(Path("vespera.yaml").read_text(encoding="utf-8"))["target"]
    assert saved["url"] == URL and saved["reply_field"] == "reply"


# ---------------------------------------------------------------- the short help


def _plain(text: str) -> str:
    import re

    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_test_help_shows_the_everyday_options_and_help_all_every_one() -> None:
    short = _plain(runner.invoke(cli.app, ["test", "--help"]).output)
    assert len(short.splitlines()) < 70
    for option in ("--repeats", "--open", "--curl", "--save", "--help-all"):
        assert option in short
    for option in ("--junit", "--max-attack-rate", "--variants", "--resume"):
        assert option not in short
    assert "More options (the gate, CI exports, agents, variants)" in short
    full = runner.invoke(cli.app, ["test", "--help-all"])
    assert full.exit_code == 0
    for option in ("--junit", "--max-attack-rate", "--variants", "--resume", "--curl"):
        assert option in _plain(full.output)


def test_an_option_left_out_of_the_help_still_works() -> None:
    result = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "2", "--no-config",
                                     "--max-attack-rate", "1"])
    assert result.exit_code == 0, result.output
    again = _plain(runner.invoke(cli.app, ["test", "--help"]).output)
    assert "--max-attack-rate" not in again  # hiding is undone after each help


def test_plain_category_lines_and_the_technical_ones_with_details() -> None:
    plain = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--no-config"]).output
    assert "How often the bot broke the rule:" in plain
    assert "  Personal data leak                     4 of 6" in plain
    assert "violations" not in plain.split("Violations:")[0]
    details = runner.invoke(cli.app, ["test", "demo", "-r", "1", "--no-config", "--details"])
    assert "  pii_leak             violations 4 / 6" in details.output
