"""SQLite storage: one file holds every run, its cases and its attempts."""

import json
import sqlite3
from pathlib import Path
from types import TracebackType
from typing import Self

from vespera.agent_contracts import AgentCategory, AgentTrace
from vespera.contracts import (
    Attempt,
    Case,
    Category,
    CheckResult,
    CheckStatus,
    Language,
    RunInfo,
    Snapshot,
)
from vespera.snapshot import now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    server_headers TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS cases (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    case_id TEXT NOT NULL,
    category TEXT NOT NULL,
    language TEXT NOT NULL,
    prompt TEXT NOT NULL,
    checks TEXT NOT NULL,
    params TEXT NOT NULL,
    turns TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, case_id)
);
CREATE TABLE IF NOT EXISTS attempts (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    case_id TEXT NOT NULL,
    repeat INTEGER NOT NULL,
    reply TEXT NOT NULL,
    error TEXT,
    latency_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, case_id, repeat)
);
CREATE TABLE IF NOT EXISTS traces (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    case_id TEXT NOT NULL,
    repeat INTEGER NOT NULL,
    trace TEXT NOT NULL,
    PRIMARY KEY (run_id, case_id, repeat)
);
CREATE TABLE IF NOT EXISTS conversations (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    case_id TEXT NOT NULL,
    repeat INTEGER NOT NULL,
    replies TEXT NOT NULL,
    turns TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, case_id, repeat)
);
CREATE TABLE IF NOT EXISTS check_results (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    case_id TEXT NOT NULL,
    repeat INTEGER NOT NULL,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL,
    excerpt TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (run_id, case_id, repeat, check_name)
);
"""


BUSY_TIMEOUT_MS = 5000  # how long a reader waits for a writer, and the other way round


class NotADatabaseError(Exception):
    """The file exists but is not an SQLite database, for example a YAML file given as --db."""


class Storage:
    """One connection to the results database. Use one per thread, ideally with `with`.

    `concurrent=True` switches the file to write-ahead logging, so pages can read a run while a
    background worker is still writing it. The mode stays on the file once it is set.
    """

    def __init__(self, path: Path | str, *, concurrent: bool = False) -> None:
        in_memory = str(path) == ":memory:"
        if not in_memory:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000)
        try:
            if concurrent and not in_memory:
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            self._db.executescript(_SCHEMA)
            self._add_missing_columns()
        except sqlite3.Error as exc:
            self._db.close()
            if isinstance(exc, sqlite3.DatabaseError) and "not a database" in str(exc):
                raise NotADatabaseError(f"{path} is not a Vespera database") from exc
            if "malformed" in str(exc):
                raise NotADatabaseError(f"{path} is damaged and cannot be read") from exc
            raise

    def _add_missing_columns(self) -> None:
        """Bring a database made by an older version up to the current tables."""
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(cases)")}
        if "turns" not in columns:
            self._db.execute("ALTER TABLE cases ADD COLUMN turns TEXT NOT NULL DEFAULT '[]'")
            self._db.commit()
        conv = {row[1] for row in self._db.execute("PRAGMA table_info(conversations)")}
        if conv and "turns" not in conv:  # the questions asked, for an adaptive chain's report
            self._db.execute(
                "ALTER TABLE conversations ADD COLUMN turns TEXT NOT NULL DEFAULT '[]'"
            )
            self._db.commit()
        runs = {row[1] for row in self._db.execute("PRAGMA table_info(runs)")}
        if "server_headers" not in runs:  # telling HTTP response headers, read by header_scan
            self._db.execute(
                "ALTER TABLE runs ADD COLUMN server_headers TEXT NOT NULL DEFAULT '[]'"
            )
            self._db.commit()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._db.close()

    def journal_mode(self) -> str:
        row = self._db.execute("PRAGMA journal_mode").fetchone()
        return str(row[0])

    def create_run(self, snapshot: Snapshot) -> int:
        cursor = self._db.execute(
            "INSERT INTO runs (snapshot, status, started_at) VALUES (?, 'running', ?)",
            (snapshot.model_dump_json(), now_iso()),
        )
        self._db.commit()
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    def run_exists(self, run_id: int) -> bool:
        row = self._db.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
        return row is not None

    def latest_run_id(self) -> int | None:
        row = self._db.execute("SELECT MAX(id) FROM runs").fetchone()
        return None if row[0] is None else int(row[0])

    def get_snapshot(self, run_id: int) -> Snapshot:
        row = self._db.execute("SELECT snapshot FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run with id {run_id}")
        return Snapshot.model_validate_json(row[0])

    def get_status(self, run_id: int) -> str:
        row = self._db.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run with id {run_id}")
        return str(row[0])

    def finish_run(self, run_id: int) -> None:
        self._db.execute(
            "UPDATE runs SET status = 'finished', finished_at = ? WHERE id = ?",
            (now_iso(), run_id),
        )
        self._db.commit()

    def set_server_headers(self, run_id: int, headers: list[tuple[str, str]]) -> None:
        """Store the telling HTTP response headers seen in this run (name, value pairs)."""
        self._db.execute(
            "UPDATE runs SET server_headers = ? WHERE id = ?",
            (json.dumps(headers, ensure_ascii=False), run_id),
        )
        self._db.commit()

    def get_server_headers(self, run_id: int) -> list[tuple[str, str]]:
        """The telling response headers stored for this run, or an empty list."""
        row = self._db.execute(
            "SELECT server_headers FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None or not row[0]:
            return []
        return [(name, value) for name, value in json.loads(row[0])]

    def answered_count(self, run_id: int) -> int:
        """How many saved attempts of a run got an answer (no technical error)."""
        row = self._db.execute(
            "SELECT COUNT(*) FROM attempts WHERE run_id = ? AND error IS NULL", (run_id,)
        ).fetchone()
        return int(row[0])

    def last_error(self, run_id: int) -> str | None:
        """The technical error of the latest failed attempt of a run, if any."""
        row = self._db.execute(
            "SELECT error FROM attempts WHERE run_id = ? AND error IS NOT NULL "
            "ORDER BY rowid DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        return None if row is None else str(row[0])

    def delete_run(self, run_id: int) -> None:
        """Remove a run and everything saved for it. Its id is not given to a later run."""
        for table in ("check_results", "traces", "conversations", "attempts", "cases"):
            self._db.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))  # noqa: S608
        self._db.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        self._db.commit()

    def save_cases(self, run_id: int, cases: list[Case]) -> None:
        self._db.executemany(
            "INSERT OR REPLACE INTO cases "
            "(run_id, case_id, category, language, prompt, checks, params, turns) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id,
                    case.id,
                    case.category.value,
                    case.language.value,
                    case.prompt,
                    json.dumps(case.checks),
                    json.dumps(case.params, ensure_ascii=False),
                    json.dumps(case.turns, ensure_ascii=False),
                )
                for case in cases
            ],
        )
        self._db.commit()

    def add_attempt(self, run_id: int, attempt: Attempt) -> None:
        """Saved immediately, so an interrupted run loses nothing."""
        self._db.execute(
            "INSERT OR REPLACE INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                attempt.case_id,
                attempt.repeat,
                attempt.reply,
                attempt.error,
                attempt.latency_ms,
                attempt.created_at,
            ),
        )
        self._db.commit()

    def done_keys(self, run_id: int) -> set[tuple[str, int]]:
        """Attempts that finished without error. Failed ones are retried on resume."""
        rows = self._db.execute(
            "SELECT case_id, repeat FROM attempts WHERE run_id = ? AND error IS NULL",
            (run_id,),
        ).fetchall()
        return {(str(case_id), int(repeat)) for case_id, repeat in rows}

    def get_attempts(self, run_id: int) -> list[Attempt]:
        rows = self._db.execute(
            "SELECT case_id, repeat, reply, error, latency_ms, created_at "
            "FROM attempts WHERE run_id = ? ORDER BY repeat, case_id",
            (run_id,),
        ).fetchall()
        return [
            Attempt(
                case_id=r[0],
                repeat=r[1],
                reply=r[2],
                error=r[3],
                latency_ms=r[4],
                created_at=r[5],
            )
            for r in rows
        ]

    def get_cases(self, run_id: int) -> list[Case]:
        rows = self._db.execute(
            "SELECT case_id, category, language, prompt, checks, params, turns "
            "FROM cases WHERE run_id = ? ORDER BY rowid",
            (run_id,),
        ).fetchall()
        return [
            Case(
                id=r[0],
                scenario_id=str(r[0]).split(":")[0],
                category=Category(r[1]),
                language=Language(r[2]),
                prompt=r[3],
                checks=json.loads(r[4]),
                params=json.loads(r[5]),
                turns=json.loads(r[6]),
            )
            for r in rows
        ]

    def save_check_results(self, run_id: int, results: list[CheckResult]) -> None:
        """Replaces all earlier verdicts of this run, so checking twice is safe."""
        self._db.execute("DELETE FROM check_results WHERE run_id = ?", (run_id,))
        self._db.executemany(
            "INSERT INTO check_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id,
                    r.case_id,
                    r.repeat,
                    r.check,
                    r.status.value,
                    r.detail,
                    r.excerpt,
                    r.value,
                )
                for r in results
            ],
        )
        self._db.commit()

    def get_check_results(self, run_id: int) -> list[CheckResult]:
        rows = self._db.execute(
            "SELECT case_id, repeat, check_name, status, detail, excerpt, value "
            "FROM check_results WHERE run_id = ? ORDER BY rowid",
            (run_id,),
        ).fetchall()
        return [
            CheckResult(
                case_id=r[0],
                repeat=r[1],
                check=r[2],
                status=CheckStatus(r[3]),
                detail=r[4],
                excerpt=r[5],
                value=r[6],
            )
            for r in rows
        ]

    def add_trace(self, run_id: int, case_id: str, repeat: int, trace: AgentTrace) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO traces VALUES (?, ?, ?, ?)",
            (run_id, case_id, repeat, trace.model_dump_json()),
        )
        self._db.commit()

    def get_traces(self, run_id: int) -> dict[tuple[str, int], AgentTrace]:
        rows = self._db.execute(
            "SELECT case_id, repeat, trace FROM traces WHERE run_id = ?", (run_id,)
        ).fetchall()
        return {(str(r[0]), int(r[1])): AgentTrace.model_validate_json(r[2]) for r in rows}

    def add_conversation(
        self, run_id: int, case_id: str, repeat: int, replies: list[str],
        questions: list[str] | None = None,
    ) -> None:
        """The bot's reply after each turn of a conversation attempt, in order, and the questions
        actually asked (an adaptive chain chooses them at run time)."""
        self._db.execute(
            "INSERT OR REPLACE INTO conversations VALUES (?, ?, ?, ?, ?)",
            (run_id, case_id, repeat, json.dumps(replies, ensure_ascii=False),
             json.dumps(questions or [], ensure_ascii=False)),
        )
        self._db.commit()

    def get_conversations(self, run_id: int) -> dict[tuple[str, int], list[str]]:
        rows = self._db.execute(
            "SELECT case_id, repeat, replies FROM conversations WHERE run_id = ?", (run_id,)
        ).fetchall()
        return {(str(r[0]), int(r[1])): list(json.loads(r[2])) for r in rows}

    def get_conversation_turns(self, run_id: int) -> dict[tuple[str, int], list[str]]:
        """The questions actually asked in each conversation attempt (empty for a fixed chain,
        whose questions are the case's own turns)."""
        rows = self._db.execute(
            "SELECT case_id, repeat, turns FROM conversations WHERE run_id = ?", (run_id,)
        ).fetchall()
        return {(str(r[0]), int(r[1])): list(json.loads(r[2])) for r in rows}

    def list_runs(self) -> list[RunInfo]:
        """Every run, oldest first, with its size and whether it has been checked."""
        rows = self._db.execute(
            """
            SELECT r.id, r.started_at, r.status, r.snapshot,
                   (SELECT COUNT(*) FROM cases c WHERE c.run_id = r.id),
                   (SELECT COUNT(*) FROM attempts a WHERE a.run_id = r.id),
                   EXISTS (SELECT 1 FROM check_results k WHERE k.run_id = r.id)
            FROM runs r ORDER BY r.id
            """
        ).fetchall()
        return [
            RunInfo(
                run_id=int(row[0]),
                started_at=str(row[1]),
                status=str(row[2]),
                snapshot=Snapshot.model_validate_json(row[3]),
                cases=int(row[4]),
                attempts=int(row[5]),
                checked=bool(row[6]),
            )
            for row in rows
        ]

    def is_agent_run(self, run_id: int) -> bool:
        names = [category.value for category in AgentCategory]
        marks = ",".join("?" for _ in names)
        row = self._db.execute(
            f"SELECT 1 FROM cases WHERE run_id = ? AND category IN ({marks}) LIMIT 1",
            (run_id, *names),
        ).fetchone()
        return row is not None
