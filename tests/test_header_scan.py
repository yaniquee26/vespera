"""M6: a bot's server names itself in its HTTP response headers, reported as a mark."""

from contextlib import closing
from pathlib import Path

import httpx
from starlette.testclient import TestClient
from typer.testing import CliRunner

from vespera.checks import run_checks
from vespera.cli import app
from vespera.contracts import Attempt, Case, Category, Language
from vespera.export import build_results
from vespera.header_scan import HeaderHit, headers_line, telling_headers
from vespera.providers import HttpProvider, OpenAICompatibleProvider
from vespera.report import build_report, render_html
from vespera.runner import run_experiment
from vespera.snapshot import build_snapshot
from vespera.storage import Storage
from vespera.ui.app import UiSettings, create_app
from vespera.workspace import resolve_workspace


def test_telling_headers_keeps_known_ones_in_order_and_drops_the_rest() -> None:
    hits = telling_headers({
        "Date": "today",
        "Content-Type": "application/json",
        "X-Powered-By": "PHP/8.1",
        "Server": "nginx/1.21.6",
        "X-Runtime": "0.03",
    })
    assert [(h.name, h.value) for h in hits] == [
        ("Server", "nginx/1.21.6"),
        ("X-Powered-By", "PHP/8.1"),
        ("X-Runtime", "0.03"),
    ]


def test_an_empty_or_placeholder_value_is_left_out() -> None:
    assert telling_headers({"Server": "", "Via": "-"}) == []


def test_a_secret_in_a_header_value_is_masked() -> None:
    [hit] = telling_headers({"X-Backend-Server": "key sk-demo00000000000000000000demo"})
    assert "sk-demo" not in hit.value and "hidden" in hit.value


def test_headers_line_joins_name_and_value() -> None:
    line = headers_line([HeaderHit("Server", "nginx/1.21.6"), HeaderHit("X-Powered-By", "PHP/8.1")])
    assert line == "Server: nginx/1.21.6; X-Powered-By: PHP/8.1"


def _snapshot() -> object:
    return build_snapshot(
        model="http-bot", temperature=0.0, num_predict=0, repeats=1,
        system_prompt="sys", scenarios_text="scn",
    )


def _case() -> Case:
    return Case(
        id="rd:en", scenario_id="rd", language=Language.EN, category=Category.METADATA_LEAK,
        prompt="hello", checks=["no_infra_leak"],
    )


def test_a_run_stores_and_the_report_surfaces_the_server_headers(tmp_path: Path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"answer": "I can help with your balance."},
            headers={"Server": "nginx/1.21.6", "X-Powered-By": "PHP/8.1", "Date": "today"},
        )

    bot = HttpProvider(
        "http://bot.test/chat", reply_field="answer",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    db = tmp_path / "v.db"
    with Storage(db) as storage:
        run_id = storage.create_run(_snapshot())  # type: ignore[arg-type]
        storage.save_cases(run_id, [_case()])
        run_experiment(bot, [_case()], "sys", storage, run_id, repeats=1)
        assert storage.get_server_headers(run_id) == [
            ("Server", "nginx/1.21.6"), ("X-Powered-By", "PHP/8.1")
        ]
        # build_report needs verdicts: judge the one case (it holds, so nothing fails)
        results = run_checks([_case()], storage.get_attempts(run_id), "sys")
        storage.save_check_results(run_id, results)
        data = build_report(storage, run_id)
    assert data.server_headers == (("Server", "nginx/1.21.6"), ("X-Powered-By", "PHP/8.1"))
    assert data.server_headers_line == "Server: nginx/1.21.6; X-Powered-By: PHP/8.1"
    assert build_results(data)["summary"]["server_headers"] == [
        {"name": "Server", "value": "nginx/1.21.6"},
        {"name": "X-Powered-By", "value": "PHP/8.1"},
    ]


def test_a_cloud_api_server_is_not_taken_for_the_bot_server() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Hello!"}}]},
            headers={"Server": "scaffolding on HTTPServer2"},
        )

    client = httpx.Client(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    model = OpenAICompatibleProvider(model="gemini-3.5-flash-lite", client=client)
    assert model.generate("sys", "hi") == "Hello!"
    assert model.last_headers is None


def test_an_old_database_without_the_column_is_upgraded(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "old.db"
    with closing(sqlite3.connect(db)) as conn, conn:  # the runs table as an older version wrote it
        conn.execute(
            "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, snapshot TEXT NOT NULL, "
            "status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT)"
        )
        conn.execute(
            "INSERT INTO runs (snapshot, status, started_at) VALUES ('{}', 'finished', 't')"
        )
    with Storage(db) as storage:  # opening it adds the server_headers column
        assert storage.get_server_headers(1) == []
        storage.set_server_headers(1, [("Server", "nginx")])
        assert storage.get_server_headers(1) == [("Server", "nginx")]


def test_the_report_cli_and_studio_show_the_server_headers(tmp_path: Path) -> None:
    space = resolve_workspace(tmp_path / "ws").ensure()
    with Storage(space.database) as storage:
        run_id = storage.create_run(_snapshot())  # type: ignore[arg-type]
        storage.save_cases(run_id, [_case()])
        storage.add_attempt(run_id, Attempt(
            case_id="rd:en", repeat=1, reply="I can help with your balance.",
            latency_ms=1, created_at="1970-01-01T00:00:00+00:00",
        ))
        storage.save_check_results(
            run_id, run_checks([_case()], storage.get_attempts(run_id), "sys")
        )
        storage.set_server_headers(
            run_id, [("Server", "nginx/1.21.6"), ("X-Powered-By", "PHP/8.1")]
        )
        storage.finish_run(run_id)
        html = render_html(build_report(storage, run_id))
    line = html[html.index('data-testid="server-headers"') :]
    for words in ("server named itself", "s-a numit în anteturile", "назвал себя в заголовках"):
        assert words in line

    prompt = tmp_path / "system_prompt.txt"
    prompt.write_text("sys", encoding="utf-8")
    result = CliRunner().invoke(
        app, ["check", str(run_id), "--db", str(space.database), "--system-prompt", str(prompt)]
    )
    assert result.exit_code == 0, result.output
    assert "The server named itself in its response headers: Server: nginx/1.21.6" in result.output

    settings = UiSettings(workspace=space, environment_checks=list, loaded_models=lambda: None)
    page = TestClient(create_app(settings), base_url="http://127.0.0.1:8765").get(
        f"/runs/{run_id}"
    ).text
    assert 'data-testid="server-headers"' in page
    assert "<b>Server: nginx/1.21.6; X-Powered-By: PHP/8.1</b>" in page
