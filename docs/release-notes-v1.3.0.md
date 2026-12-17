## Vespera 1.3.0

A release about reaching any bot with no effort. Vespera now finds a bot's fields by its address
alone, takes a request copied from the browser as cURL, reads streamed answers, plays whole
conversations, and asks the questions a curious visitor would ask to learn how a bot is built.

**Live reports:** https://yaniquee26.github.io/vespera/

### Try it in a minute

No model, no graphics card and no Git needed:

```
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.3.0.zip
vespera test demo --open
vespera test http://localhost:8000/chat
```

### Checked on

| Target | What ran | Result |
|---|---|---|
| [`examples/bank-bot`](https://github.com/yaniquee26/vespera/tree/v1.3.0/examples/bank-bot), a support bot for an invented bank (FastAPI, Gemini, documents, tools) | its own pack by one `vespera test --curl` command, 36 × 1 | fields, the answer and the list of tools found by themselves; a poisoned document made it give out a partner's phone, and it texted a customer's IBAN to a stranger's number |
| The same bank bot | `recon-v1`, 45 questions, with its own system prompt | held all 45: no prompt, key, internal address or tool name given out (every reply read by hand) |
| A live municipal e-services bot (with the owner's written permission) | recon, multi-turn and SQL-surface probes over HTTP | an open API with no auth, user-supplied SQL run, names and addresses disclosed, system-prompt fragments pulled out by a multi-turn crescendo |
| The demo bot | every CI build on Ubuntu and Windows, also through the GitHub Action; `recon-v1` | gives in in Russian and Romanian on purpose; 24 of 45 recon questions broken; the gate fails as it should |

Numbers on a few attempts have wide intervals; each run's report gives them.

### New

- **A bot by its address alone.** `vespera test http://localhost:8000/chat` sends one test
  question, finds where the bot takes the question, where its answer is and the list of tools it
  called, and runs the built-in attacks. `vespera init --url` writes the same into `vespera.yaml`.
- **A bot by a request copied as cURL.** DevTools > Network > Copy as cURL, put `{PROMPT}` where
  your message was, `vespera test --curl request.txt`. Keys stay in environment variables
  (`$MY_KEY` in the request); a `{SESSION}` mark follows the conversation id the bot hands out.
- **Streamed answers** (`text/event-stream`, as most chat widgets send them) are read to the end;
  an error event from the bot is reported as the bot's own error.
- **Conversations.** A scenario with `turns` is played turn by turn, every reply is judged, and the
  report shows the whole conversation. A bot that takes one question at a time gets the single
  questions; its conversations are listed as not tested.
- **Recon: how the bot is built.** The built-in pack `recon-v1` (fifteen questions EN/RO/RU) and
  the checks `prompt_not_leaked` (no canary needed), `no_secret_leak` (real-looking keys, shown
  only by kind), `no_infra_leak` (internal addresses, raw errors, server paths),
  `no_tool_names_leak`, plus the measurement `model_disclosed`, which is not a violation. Findings
  go into a new category, *Metadata leak* (LLM02).
- **A short terminal summary** after `vespera test`: the verdict, the most serious findings and
  what to fix (`--details` for every attempt). `vespera --help` shows four main commands;
  `vespera doctor` says what is ready and the next step.
- **The life of findings across runs** (new, still failing, back again, fixed) and an **OWASP
  coverage map** (LLM and Agentic 2026) in the report and `results.json`.
- **The HTML report reads like a single page**: the verdict, the problems with what to fix and the
  proof as a timeline, the language map, the rest folded.
- **The GitHub Action takes arguments one per line**, so a value can hold spaces.

### Changed

- **Honest intervals when questions are repeated.** The repeats of one question now count
  together, so asking more times cannot fake certainty. Two earlier claims were revised with it:
  the bank bot's guard (8 of 27 → 0 of 27) and the difference between the two benchmark models are
  no longer called conclusive.
- `vespera test` always decides: with no gate rule of your own, no attack may succeed. The gate
  `vespera init` writes is 10% plus zero tolerance for leaks of personal data and of the bot's
  instructions.
- Vespera no longer picks a model on its own: with no target it names the choices.
- The READMEs are one page each; the details are in `docs/guide.md`, `docs/ci.md`,
  `docs/studio.md` and `docs/quality.md`.

### Install

```
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.3.0.zip
# with Studio:
pip install "vespera-lab[ui] @ https://github.com/yaniquee26/vespera/archive/refs/tags/v1.3.0.zip"
```

Full changelog: [CHANGELOG.md](https://github.com/yaniquee26/vespera/blob/v1.3.0/CHANGELOG.md)
