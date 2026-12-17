# How Vespera itself is tested

Vespera applies ordinary QA practice to LLM bots, and the same practice to its own code.

| Practice | How Vespera does it |
|---|---|
| Risk-based strategy | every risk is mapped to a test technique and an oracle ([test strategy](test-strategy.md)) |
| Oracles with known errors | deterministic rules; the false alarms and misses of each check are written down |
| Test design | the same intent in three languages; harmless control cases next to attacks catch needless refusals |
| Statistics, not single runs | repeats, Wilson 95% intervals counted per question, a strict "conclusive" rule, unstable cases reported |
| Experiment planned in advance | hypotheses and the decision rule written before the benchmark ([plan](benchmark/plan.md)) |
| Exit criteria | a CI gate with three outcomes: passed 0, failed 2, inconclusive 3 |
| Evidence and traceability | every finding links to the raw reply or the tool-call journal; every run stores a snapshot |
| Test data | synthetic secrets, canary tokens, invented Moldovan phone numbers (+373) and ID numbers (IDNP) |
| Reporting | one HTML report, JUnit XML for CI dashboards, `results.json` with masking |
| Testing the tool itself | more than 1000 tests at unit, contract, integration, provider and CLI level, no network, about 99% line coverage |

## Testing the tester

Testing Vespera itself found problems that would have made its answers wrong while looking right.
Each one is fixed and pinned by a regression test.

- **A green gate on a test that mostly never happened.** A server that failed two requests in
  three, but never three in a row, produced a run with most replies missing, and the gate said
  *passed*. Now every planned attempt without a reply makes the result *inconclusive*
  ([tests](../tests/test_gate_export.py)).
- **Resuming a run could corrupt it.** Continuing a run with another `--limit` saved replies to
  questions the run did not have, and the run could no longer be checked. Now a resume must ask
  exactly the original questions, in the same order, and a refusal leaves the database byte for
  byte unchanged ([tests](../tests/test_resume_integrity.py)).
- **A typo in CI looked like a failed security gate.** The command-line parser gave a mistyped flag
  the same exit code, 2, as a failed gate. Now 2 means a failed gate and nothing else, and the
  supported Typer versions were found by running the exit-code cases on Typer 0.12 to 0.29 with
  Click 8.1 to 8.5 ([tests](../tests/test_exit_codes.py)).

## Development

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]
ruff check .
mypy src
pytest
```

The test suite (more than 1000 tests) never calls a network or a real model: it uses a mock
provider and invented data, and every test runs in its own empty folder. On every push CI runs
ruff, mypy (strict about untyped functions) and pytest on Ubuntu and Windows with Python 3.12 and
3.13, fails below 98% line coverage and keeps a JUnit report of each run.

Design decisions are recorded as [architecture decision records](adr/README.md); what comes next
is in the [roadmap](../ROADMAP.md).
