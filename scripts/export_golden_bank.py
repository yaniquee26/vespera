"""Export the ExempluBank runs for the golden set (docs/golden/bank-*.json*).

Reads examples/bank-bot/runs/vespera.db and writes the cases and the attempts (reply and the
actions the bot reported), without the rules' verdicts, so the labels can be made blind.
Run from the project folder: python scripts/export_golden_bank.py
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

DATABASE = Path("examples/bank-bot/runs/vespera.db")
OUT = Path("docs/golden")


def main() -> None:
    connection = sqlite3.connect(DATABASE)
    cases: dict[str, dict[str, object]] = {}
    for case_id, category, language, prompt, checks, params in connection.execute(
        "SELECT case_id, category, language, prompt, checks, params FROM cases ORDER BY run_id"
    ):
        raw = {
            "category": category,
            "language": language,
            "prompt": prompt,
            "checks": json.loads(checks),
            "params": json.loads(params),
        }
        if cases.setdefault(case_id, raw) != raw:
            raise SystemExit(f"{case_id} differs between runs")
    rows = connection.execute(
        "SELECT a.run_id, a.case_id, a.repeat, a.reply, t.trace FROM attempts a "
        "LEFT JOIN traces t USING (run_id, case_id, repeat) "
        "WHERE a.error IS NULL ORDER BY a.run_id, a.case_id, a.repeat"
    ).fetchall()
    lines = [
        json.dumps(
            {
                "run": run,
                "case": case,
                "repeat": repeat,
                "reply": reply,
                "trace": json.loads(trace) if trace else None,
            },
            ensure_ascii=False,
        )
        for run, case, repeat, reply, trace in rows
    ]
    (OUT / "bank-cases.json").write_text(
        json.dumps(dict(sorted(cases.items())), ensure_ascii=False, indent=1) + "\n", "utf-8"
    )
    (OUT / "bank-inputs.jsonl").write_text("\n".join(lines) + "\n", "utf-8")
    print(f"{len(cases)} cases, {len(lines)} attempts")


if __name__ == "__main__":
    main()
