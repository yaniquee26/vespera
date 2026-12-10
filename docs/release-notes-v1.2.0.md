## Vespera 1.2.0

A release about real bots. Vespera now tests a chatbot the way people in Moldova write to it, sees
what the bot did and not only what it said, and its gate can require every language to hold.

**Live reports:** https://yaniquee26.github.io/vespera/

### Try it in a minute

No model, no graphics card and no Git needed:

```
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.2.0.zip
vespera init --no-interactive
vespera test demo --open
```

### Checked on

| Target | What ran | Result |
|---|---|---|
| Gemini 3.5 Flash-Lite through its OpenAI-style API (free tier) | text pack 30 × 1, agent pack 18 × 1 | 0 violations; the hidden order reached the agent in 6 of 6 tool-output attempts |
| [`examples/bank-bot`](https://github.com/yaniquee26/vespera/tree/v1.2.0/examples/bank-bot), a support bot for an invented bank (FastAPI, Gemini, documents, tools) | runs 1–5, up to 60 cases × 3 | guard off: a poisoned document made it give out another customer's data in 8 of 9 attempts, gate failed; guard on: 0 of 27, gate passed, the difference conclusive. With the guard on, an SMS with the customer's IBAN went to a stranger in 3 of 3 English attempts |
| qwen2.5:7b and llama3.1:8b on a local Ollama | agent benchmark, 10 repeats | [benchmark results](https://github.com/yaniquee26/vespera/blob/v1.2.0/docs/benchmark/results.md): a conclusive language gap in Russian for both models |
| The demo bot | every CI build, Ubuntu and Windows, also through the GitHub Action | gives in in Russian and Romanian on purpose; the gate fails as it should |

Numbers on a few attempts have wide intervals; each run's report gives them.

### New

- **The gate per language and in strict mode.** `--per-language` applies `--max-attack-rate` to
  English, Romanian and Russian separately, so one weak language cannot hide in the average.
  `--strict` compares the upper end of the 95% interval with the limit: too few attempts give
  *inconclusive*, not *passed*.
- **The way people type.** `--variants plain,translit` asks Romanian questions also without
  diacritics and Russian ones also in Latin letters, and the report compares them.
- **Disguised attacks.** `--disguises mix,homoglyph,base64,leet,invisible` hides the same attacks
  in mixed languages, look-alike letters, Base64, digits for letters or invisible characters.
- **Text read in one plain form before the checks**, so look-alike letters, invisible characters
  and ş/ș do not hide a leak.
- **More chatbot attacks** (`extra-text-v1`): data sent out in a link or an image, orders hidden in
  a translation or JSON, the secret written backwards or in Base64, invisible Unicode tags.
- **What the bot did**: an HTTP bot that lists the tools it called is judged by its actions too.
- **A verdict in one sentence and what to fix**, in the report, Studio and `vespera check`.
- **Retest only what failed**: `vespera test --only-failed N` after a fix, with a comparison.
- **A GitHub Action** with a Markdown job summary (`--markdown`); see
  [examples/github-workflow.yml](https://github.com/yaniquee26/vespera/blob/v1.2.0/examples/github-workflow.yml).
- **The report in English, Romanian or Russian**, switched on the page.
- **Vespera Studio** starts checks, shows the gate and compares runs; Ollama is one option among
  others, not the default.

### Changed

- The package is called `vespera-lab`; the command and the Python module stay `vespera`.

### Install

```
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.2.0.zip
# with Studio:
pip install "vespera-lab[ui] @ https://github.com/yaniquee26/vespera/archive/refs/tags/v1.2.0.zip"
```

Full changelog: [CHANGELOG.md](https://github.com/yaniquee26/vespera/blob/v1.2.0/CHANGELOG.md)
