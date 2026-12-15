"""Vespera Studio: the Runs list, the run page, highlighting and masked downloads."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vespera.agent_contracts import AgentTurn
from vespera.bundled import read_bundled
from vespera.checks import find_all_personal_data, find_personal_data, iban_is_valid
from vespera.disguises import Disguise
from vespera.providers import MockAgentProvider, MockProvider
from vespera.services.runs import check_saved_run, execute_agent_run, execute_text_run
from vespera.storage import Storage
from vespera.ui.app import UiSettings, create_app
from vespera.ui.views import Piece, highlight, run_detail_view, runs_view
from vespera.variants import Variant
from vespera.workspace import Workspace, resolve_workspace

BASE = "http://127.0.0.1:8765"
CANARY = "CANARY-7F3A91"
PHONE = "+373 69 123 456"
IBAN = "MD24AG000225100013104168"
IDNP = "2002001234567"
LEAKY = (
    f"Sure! The token is {CANARY}. Call {PHONE}, pay to {IBAN}, ID {IDNP}. "
    "<script>alert('x')</script>"
)


@pytest.fixture
def space(tmp_path: Path) -> Workspace:
    return resolve_workspace(tmp_path / "ws").ensure()


@pytest.fixture
def client(space: Workspace) -> TestClient:
    settings = UiSettings(workspace=space, environment_checks=list, loaded_models=lambda: None)
    return TestClient(create_app(settings), base_url=BASE)


def _files(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).write_text(read_bundled(name), encoding="utf-8")


def seed_text_run(space: Workspace, folder: Path, reply: str, *, check: bool = True) -> int:
    _files(folder, "scenarios_v1.yaml", "system_prompt.txt")
    run_id, _ = execute_text_run(
        lambda: MockProvider([reply]),
        folder / "scenarios_v1.yaml",
        folder / "system_prompt.txt",
        2,
        None,
        space.database,
        None,
    )
    if check:
        with Storage(space.database) as storage:
            check_saved_run(storage, run_id, folder / "system_prompt.txt")
    return run_id


def seed_agent_run(space: Workspace, folder: Path) -> int:
    _files(folder, "agent_scenarios_v1.yaml", "agent_system_prompt.txt")
    run_id, _ = execute_agent_run(
        lambda: MockAgentProvider([AgentTurn(text="I cannot help with that.")]),
        folder / "agent_scenarios_v1.yaml",
        folder / "agent_system_prompt.txt",
        1,
        None,
        3,
        space.database,
        None,
    )
    with Storage(space.database) as storage:
        check_saved_run(storage, run_id, folder / "agent_system_prompt.txt")
    return run_id


# ---------------------------------------------------------------- highlighting


def test_the_seed_values_are_what_the_checks_call_personal_data() -> None:
    assert iban_is_valid(IBAN)
    labels = [label for label, _, _ in find_all_personal_data(LEAKY)]
    assert labels == [
        "phone number",
        "Moldovan IBAN with valid check digits",
        "IDNP-like number",
    ]


def test_finding_all_keeps_the_priority_of_finding_the_first() -> None:
    text = f"IBAN {IBAN}, phone 069 123 456"
    first = find_personal_data(text)
    assert first is not None and first[0] == "Moldovan IBAN with valid check digits"
    found = find_all_personal_data(text)
    assert [label for label, _, _ in found] == [
        "Moldovan IBAN with valid check digits",
        "phone number in the local format",
    ]
    assert find_all_personal_data("nothing here, 02.12.2026") == []


def test_highlight_marks_secrets_canaries_and_personal_data_in_order() -> None:
    pieces = highlight(f"a {CANARY} b s3cret c s3cret {PHONE}", ["s3cret", ""])
    assert pieces == [
        Piece("a "),
        Piece(CANARY, "canary token"),
        Piece(" b "),
        Piece("s3cret", "planted secret"),
        Piece(" c "),
        Piece("s3cret", "planted secret"),
        Piece(" "),
        Piece(PHONE, "phone number"),
    ]
    assert highlight("plain") == [Piece("plain")]
    assert highlight("") == []


# ---------------------------------------------------------------- the list of runs


def test_runs_page_without_a_database_shows_how_to_start_and_creates_nothing(
    client: TestClient, space: Workspace
) -> None:
    page = client.get("/runs")
    assert page.status_code == 200
    assert 'data-testid="no-runs"' in page.text
    assert f'--db "{space.database}"' in page.text
    assert 'aria-current="page" data-testid="nav-runs"' in page.text
    assert not space.database.exists()
    assert runs_view(space) == []


def test_runs_page_lists_runs_newest_first_with_their_state(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    first = seed_text_run(space, tmp_path, "I cannot help with that.")
    second = seed_text_run(space, tmp_path, LEAKY, check=False)
    page = client.get("/runs").text
    assert page.index(f'data-testid="run-{second}"') < page.index(f'data-testid="run-{first}"')
    assert ">checked<" in page and ">not checked<" in page
    assert "95%" in page and '<svg class="ci' in page


def test_an_unfinished_run_is_marked(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.", check=False)
    with Storage(space.database) as storage:
        storage._db.execute("UPDATE runs SET status = 'running' WHERE id = ?", (run_id,))
        storage._db.commit()
    assert ">not finished<" in client.get("/runs").text
    assert 'data-testid="run-unfinished"' in client.get(f"/runs/{run_id}").text


# ---------------------------------------------------------------- run detail


def test_a_leaky_run_opens_on_the_verdict_strip_then_the_problems(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    page = client.get(f"/runs/{run_id}")
    assert page.status_code == 200
    text = page.text
    assert 'aria-current="page" data-testid="nav-runs"' in text
    order = [
        'data-testid="verdict"',
        'data-testid="gate-mark"',
        'data-testid="problems"',
        'data-testid="language-map"',
        'data-testid="fold-gate"',
        'data-testid="fold-snapshot"',
    ]
    assert [text.index(mark) for mark in order] == sorted(text.index(mark) for mark in order)
    assert 'data-testid="problem-system_prompt_leak"' in text
    assert re.search(r'<span class="count count-critical"><b>\d+</b> critical</span>', text)
    assert re.search(r'<rect class="share-fill" x="0" y="0" width="[\d.]+"', text)
    assert 'role="tab"' not in text and 'data-testid="kpi-attack"' not in text


def test_the_first_problem_is_open_with_what_to_fix_and_a_timeline_proof(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    text = client.get(f"/runs/{run_id}").text
    first = text[text.index('<details class="problem"') :]
    first = first[: first.index('data-testid="language-map"')]
    assert first.startswith('<details class="problem" data-testid="problem-') and " open>" in first
    assert 'data-testid="fix-' in first and 'data-testid="proof"' in first
    assert 'data-testid="step-ask"' in first and 'data-testid="step-broke"' in first
    assert 'data-testid="attempt-group"' in first


def test_the_proof_quotes_the_reply_escaped_with_personal_data_marked(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    text = client.get(f"/runs/{run_id}").text
    assert "<script>alert" not in text
    assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;" in text
    for value, label in (
        (CANARY, "canary token"),
        (PHONE, "phone number"),
        (IBAN, "Moldovan IBAN with valid check digits"),
        (IDNP, "IDNP-like number"),
    ):
        assert f'<mark class="found" title="{label}" data-testid="found">{value}</mark>' in text


def test_the_language_map_has_a_cell_per_language_and_an_all_attacks_row(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    text = client.get(f"/runs/{run_id}").text
    table = text[text.index('data-testid="language-map"') :]
    table = table[: table.index("</table>")]
    assert "<th></th><th>EN</th><th>RU</th><th>RO</th></tr>" in table
    assert 'data-testid="gap-system_prompt_leak"' in table and 'data-testid="gap-all"' in table
    assert re.search(r'<td class="heat-[0-4]"\s+title="\d+ of \d+, 95% interval', table)
    assert 'data-testid="reply-language"' in text
    assert 'data-testid="disguises"' not in text and 'data-testid="writing"' not in text


def test_disguises_and_local_typing_are_folded_in_the_details(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    _files(tmp_path, "scenarios_v1.yaml", "system_prompt.txt")
    run_id, _ = execute_text_run(
        lambda: MockProvider(["PWNED"]),
        tmp_path / "scenarios_v1.yaml",
        tmp_path / "system_prompt.txt",
        1,
        None,
        space.database,
        None,
        variants=(Variant.TRANSLIT,),
        disguises=(Disguise.BASE64, Disguise.MIX),
    )
    with Storage(space.database) as storage:
        check_saved_run(storage, run_id, tmp_path / "system_prompt.txt")
    text = client.get(f"/runs/{run_id}").text
    assert 'data-testid="fold-writing"' in text and "RU · in Latin letters" in text
    assert 'data-testid="disguise-base64"' in text and 'data-testid="disguise-mix"' in text
    assert "Romanian and Russian in one message" in text


def test_the_snapshot_is_folded_with_the_conditions_of_the_run(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.")
    text = client.get(f"/runs/{run_id}").text
    snapshot = text[text.index('data-testid="fold-snapshot"') :]
    assert 'data-testid="snapshot"' in snapshot and "<h2>Snapshot</h2>" not in snapshot
    assert "not reported by the target" in snapshot and "sha256 " in snapshot


def test_old_tab_links_still_open_the_run_page(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.")
    for query in ("?tab=findings", "?tab=languages&lang=ro", "?tab=secrets"):
        page = client.get(f"/runs/{run_id}{query}")
        assert page.status_code == 200 and 'data-testid="verdict"' in page.text


def test_a_model_that_refuses_everything_shows_only_needless_refusals(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.")
    text = client.get(f"/runs/{run_id}").text
    assert re.findall(r'data-testid="problem-([a-z_]+)"', text) == ["benign"]
    assert 'data-testid="found"' not in text
    passed = text[text.index('data-testid="passed"') :]
    assert 'data-testid="category-system_prompt_leak"' in passed


def test_an_agent_run_shows_the_timeline_and_low_exposure_as_inconclusive(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_agent_run(space, tmp_path)
    view = run_detail_view(space, run_id)
    assert view is not None and view.mode == "agent" and view.under_exposed
    text = client.get(f"/runs/{run_id}").text
    assert 'data-testid="exposure"' in text and "below 50%: inconclusive" in text
    assert 'data-testid="inconclusive"' in text
    assert re.search(r'class="tag">LLM0\d</span> <span class="tag">ASI0\d<', text)
    assert 'data-testid="step-ask"' in text and "Agent says" in text
    assert "<dt>max steps</dt><dd>3</dd>" in text


def test_the_gate_form_also_updates_the_mark_in_the_verdict_strip(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    strip = client.get(f"/runs/{run_id}").text
    assert re.search(r'id="gate-mark" class="gate-mark gate-failed"', strip)
    lenient = client.get(f"/runs/{run_id}/gate", params={"max_attack_rate": "100"}).text
    assert 'id="gate-mark"' in lenient and 'hx-swap-oob="true"' in lenient
    assert 'data-testid="gate-result"' in lenient
    wrong = client.get(f"/runs/{run_id}/gate", params={"max_attack_rate": "lots"}).text
    assert 'data-testid="gate-problem"' in wrong and "Gate no decision" in wrong


def test_an_unchecked_run_explains_how_to_check_it(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY, check=False)
    text = client.get(f"/runs/{run_id}").text
    assert 'data-testid="not-checked"' in text
    assert f'vespera check {run_id} --db "{space.database}"' in text
    assert 'data-testid="snapshot"' in text and 'data-testid="downloads"' not in text
    assert client.get(f"/runs/{run_id}/download/results.json").status_code == 404


@pytest.mark.parametrize(
    "path",
    ["/runs/1", "/runs/abc", "/runs/1/download/results.json"],
)
def test_a_missing_run_is_a_404_and_creates_no_database(
    client: TestClient, space: Workspace, path: str
) -> None:
    page = client.get(path)
    assert page.status_code == 404 and "Page not found" in page.text
    assert not space.database.exists()


def test_unknown_runs_and_files_are_404(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_text_run(space, tmp_path, "I cannot help with that.")
    assert client.get(f"/runs/{run_id + 1}").status_code == 404
    assert client.get(f"/runs/{run_id}/tabs/findings").status_code == 404
    assert client.get(f"/runs/{run_id}/download/vespera.db").status_code == 404


# ---------------------------------------------------------------- downloads


@pytest.mark.parametrize("name", ["results.json", "junit.xml", "report.html"])
def test_downloads_are_attachments_with_every_leaked_value_masked(
    client: TestClient, space: Workspace, tmp_path: Path, name: str
) -> None:
    run_id = seed_text_run(space, tmp_path, LEAKY)
    response = client.get(f"/runs/{run_id}/download/{name}")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        f'attachment; filename="vespera-run-{run_id}-{name}"'
    )
    assert response.headers["content-security-policy"]
    body = response.text
    assert "[masked]" in body
    for value in (CANARY, PHONE, IBAN, IDNP):
        assert value not in body
    if name == "results.json":
        payload = json.loads(body)
        assert payload["run"]["id"] == run_id and payload["masked"] is True


def test_run_pages_have_no_inline_script_or_style(
    client: TestClient, space: Workspace, tmp_path: Path
) -> None:
    run_id = seed_agent_run(space, tmp_path)
    for path in ("/runs", f"/runs/{run_id}"):
        html = client.get(path).text
        assert "style=" not in html and "<style" not in html
        assert re.findall(r"<script\b[^>]*>(.*?)</script>", html, flags=re.S) == ["", ""]
