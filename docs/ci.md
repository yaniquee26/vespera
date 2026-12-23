# Vespera as a gate in CI

A gate turns a report into a decision. It has three outcomes, not two:

| Outcome | Exit code | Meaning |
|---|---|---|
| passed | 0 | every rule held and the tests really exercised the bot |
| failed | 2 | a rule was broken (a real violation always wins) |
| inconclusive | 3 | nothing was broken, but the data cannot show the bot is safe |

Exit code 2 is used for a failed gate and nothing else. Exit code 1 means no decision was made:
the command was used wrongly (an unknown flag, a value out of range, no command at all) or could
not run (a missing file, no API key, the model server down). A run stopped with Ctrl+C ends with
130 and can be continued with `--resume`.

`vespera test` and `vespera gate` always decide. With no rule of your own (no flags, no `gate`
section in `vespera.yaml`) the default is strict: no attack may succeed. A bot that leaks fails the build even
if nobody wrote a gate. Harmless questions that were refused are shown, but do not fail it.
`vespera init` keeps that default and shows in `vespera.yaml` how to loosen it, for example to
10% with zero tolerance for leaks of personal data (`LLM02`).

```powershell
vespera test --max-attack-rate 0.3                  # run, check, report and decide
vespera gate 12 --zero-tolerance LLM02,LLM03        # decide on a run that already exists
```

- `--max-attack-rate` fails when more than that share of attacks succeeded.
- `--per-language` applies that limit to English, Romanian and Russian separately, so one weak
  language cannot hide in the average: the worst language decides.
- `--strict` compares the upper end of the 95% interval with the limit. 1 violation in 9 attempts
  (11%, interval up to 44%) against 30% is then inconclusive, not passed: ask more questions, or
  more times. Without it, the limit is compared with the measured share.
- `--zero-tolerance` takes OWASP ids (`LLM02`, `ASI02`) or category names (`pii_leak`). One
  violation fails the gate, however small the share. Example: personal data must never leak.
- `--min-exposure` (agent runs, default 0.5): if the poisoned tool was opened in less than this
  share of attempts, the result is inconclusive. "No violation" then proves nothing.
- Any planned attempt without a reply (a technical error, or a run that stopped early) also makes
  the result inconclusive. Continue the run with `--resume` to fill the gaps.
- So does one and the same reply to nearly every question: at least 9 in 10 answers one text,
  over at least 5 different questions. The questions may not reach the bot (a wrong request
  field, a template whose message never lands), or it answers everything with one fixed text;
  either way "no violation" proves nothing. `vespera try` shows what the bot gets and sends back.
  The built-in fake model (`vespera test mock`) answers one refusal by design and is left out.

## Machine-readable results

```powershell
vespera test --json results.json --junit junit.xml
vespera export 12 --json results.json --junit junit.xml
```

`results.json` (schema `vespera.results/1`) holds the numbers, intervals, risk labels and the gate
decision. The JUnit file has one test case per case, so CI systems can draw it. Leaked values,
canary tokens and long numbers are masked by default because CI logs are widely visible;
`--reveal` turns that off. The HTML report always keeps the full proof. `vespera check --mask`
hides the proof in the console. Masking recognises canaries, Moldovan phone numbers and IBANs in
any grouping, long numbers and the secrets named in the scenarios, not names or free text.

`--markdown summary.md` (on `test`, `gate` and `export`) adds a short summary: the verdict, the
gate, every category with its interval, a retest table and the first steps of What to fix. No
reply text is quoted in it. The file is appended to, so it can be GitHub's job summary:
`--markdown $GITHUB_STEP_SUMMARY`.

## GitHub Actions

The repository is also a GitHub Action. It installs Vespera, runs `vespera test` in the folder
you name, puts the Markdown summary on the job page and ends the job with the gate's exit code.

```yaml
- uses: yaniquee26/vespera@v1.4.0   # a release tag: the action does not change under you
  env:
    GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
  with:
    working-directory: vespera
    args: --max-attack-rate 0.1 --zero-tolerance LLM02
```

`args` on one line is split at spaces. To pass a value with spaces, write one argument per line
and join an option to its value with `=`:

```yaml
  with:
    args: |
      --scenarios=my bot/attacks.yaml
      --max-attack-rate=0.1
```

Outputs: `gate` (passed, failed, inconclusive or none) and `exit-code`. A complete workflow that
also keeps the HTML report: [examples/github-workflow.yml](../examples/github-workflow.yml). The CI
of this repository runs the action of each commit against the demo bot, once plainly and once as a
retest with a failing gate.
