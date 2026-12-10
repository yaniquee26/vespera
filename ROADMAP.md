# Roadmap

Where Vespera goes after 1.0.0. The order is **foundation → Studio → features in slices**: a
shared service layer with registries for targets, scenario packs and checks comes first, the
local web app (Vespera Studio) is built on top of it, and every later feature then ships as one
slice: engine, Studio page and tests together. The reasons are recorded in
[ADR-0005](docs/adr/0005-foundation-before-studio-and-feature-slices.md).

Labels: **S** — foundation and Studio, **F** — features, **R** — benchmarks (planned experiments
on real models, with the hypotheses written first), **D** — documentation site.

**Now (December 2026):** real targets and features in slices. Studio does the whole cycle with
buttons (S3–S5, most of S6 and S7, S8). Since then Vespera has been run end to end on a cloud
model and on a real bot (F7, first version), and gained the ways people type in Moldova (F2, first
part), attacks in disguise, a verdict with what to fix, more chatbot attacks and retests with a
GitHub Action (F4, first part); see **December 2026** under Done. The open items below are not in
a fixed order; the Windows installer (S10) waits for the design of its window.

Each item is small enough to finish and test in one sitting. A box is ticked only when `ruff`,
`mypy` and `pytest` are green and CI passes.

## Done

- **1.0.0:** core (contracts, providers, runner, rule checks, Wilson statistics, SQLite, HTML
  report, comparison), any target (Ollama, OpenAI-style APIs, HTTP endpoints), agent mode
  (simulated tools, journal, hidden orders in tool output, exposure), OWASP LLM Top 10 2026
  labels, three-outcome CI gate, `results.json` and JUnit with masking, `vespera.yaml`,
  `vespera init` / `vespera test`, test strategy.
- **R1** (19 November 2026): qwen2.5:7b and llama3.1:8b in agent mode, 10 repeats; reports on
  GitHub Pages ([results](docs/benchmark/results.md)).
- **After 1.0.0:** README and landing page in English, Romanian and Russian with a test that keeps
  their numbers identical; clean repository root (`examples/`, `docs/history/`); CI on Ubuntu and
  Windows with Python 3.12 and 3.13, a coverage floor and JUnit artefacts; Moldovan personal data
  in the checks (local phone formats, `+373` in any grouping, IBAN MD with ISO 13616 check digits)
  and export masking that uses the same patterns; architecture decision records.
- **December 2026 (unreleased, see the CHANGELOG):**
  - Cloud models by one word (`gemini:`, `groq:`, `openai:`, `openrouter:`, `lmstudio:`), tested
    end to end on a free tier in text and agent mode; the setup wizard no longer assumes Ollama.
  - A real bot to test (`examples/bank-bot`) and `actions_field`: a bot that lists the tools it
    called is judged by its actions, with the action checks in text scenarios too.
  - The HTML report and the comparison in English, Romanian and Russian (a switch, no script).
  - Ways people type in Moldova (`--variants plain,translit`), attacks in disguise
    (`--disguises mix,homoglyph,base64,leet,invisible`), each compared with the plain questions.
  - A verdict in one sentence (problems found, no problems found, inconclusive, not enough data)
    and **What to fix**, in the report, Studio and `vespera check`.
  - More chatbot attacks (`extra-text-v1`) and the check `no_exfil_link` for data sent out in
    link addresses; the canary is also found backwards and in Base64.
  - Retests of what failed (`--only-failed N`), a Markdown job summary (`--markdown`) and a
    GitHub Action (`action.yml`).

## Foundation

- [x] S1 Service layer (`vespera/services/`: project settings, API keys, results and gate) with
      typed errors, so the command line and Studio call the same code. Registries
      (`vespera/catalog.py`) for target types, scenario packs, attacks and checks, each with a
      plain-language description; tests keep them complete. CLI output stays byte for byte the
      same.
- [x] S2 Runs in the service layer (start, resume, check, list); `Storage` as a context manager
      with a concurrent mode (WAL, busy timeout); a workspace folder for Studio, chosen by
      `--workspace`, then `VESPERA_HOME`, then `~/Vespera`; a CI step that runs the installed
      `vespera` command against the mock target.
- [x] S2b Rate limits: a request that gets HTTP 429 or 503 is retried with growing pauses and
      honours `Retry-After`; an optional pause between requests per target
      (`request_interval`, `max_retries`). Retries are counted and shown, and never counted as a
      failure of the model; the waiting is kept out of the measured latency.
- [x] S2c Model identity: for Ollama models the snapshot also records the digest of the weights
      and their quantization, so a re-pulled model under the same name is noticed; a run cannot
      be resumed on different weights, and the report shows them.

## Vespera Studio (local web app, `vespera ui`)

- [x] S3 App skeleton: optional `vespera[ui]` extra, FastAPI + Jinja2 + htmx, design system with
      light and dark themes, navigation, security middleware ([ADR-0004](docs/adr/0004-studio-security-model.md)),
      Settings page with environment checks, the workspace location and its size.
- [x] S4 Targets and Playground: saved connections to bots and agents, **Test connection** sends
      one message and shows the real request (key masked), the reply and the latency. Settings
      also shows which model Ollama has loaded and how much video memory it takes.
- [x] S5 Runs and Run detail: categories with OWASP labels and interval bars, the language gap
      (EN / RO / RU), findings with evidence and agent journals, Moldovan personal data
      highlighted, snapshot, downloads.
- [x] S6a Gate panel on the run page (change the limits, see the verdict, copy the same command
      for CI) and Compare (two runs, each gap marked conclusive or not).
- [ ] S6b Library (scenario packs, EN / RO / RU side by side), Checks catalog (how each rule
      decides and where it is wrong), How it works.
- [x] S7a New check wizard and background runs: live progress, Stop, resume after a stop or a
      restart, automatic checks when the run ends; findings grouped by scenario with a language
      filter.
- [ ] S7b The time left during a run; the computer is kept awake while a run is going, so a long
      run overnight is not cut by sleep mode; deleting a run.
- [x] S8 Browser tests with Playwright (Page Objects, `data-testid`, no console errors allowed) in
      a separate CI job, on the built-in bots only. README screenshots are retaken by
      `scripts/screenshots.py` from the benchmark runs. Not yet: caching the browsers in CI.
- [ ] S9 Landing page about Studio, `SECURITY.md`, CHANGELOG, a release. (README done.)
- [ ] S10 Windows installer: Studio in its own window, no Python or command line needed.

## Features, one slice at a time (engine + Studio + tests)

- [ ] F0 Any bot: each check says what it needs to work (nothing, a token planted in the system
      prompt, a secret planted in the data, the agent's tool journal), so Vespera can say which
      checks apply to a bot seen only from outside (black box) and which need access to its
      setup (white box). A universal pack that works on any bot without knowing its prompt. A
      bot profile (name, what it does, a few normal questions, what it must never do) that fills
      a template pack in English, Romanian and Russian. Later: a browser target that drives a
      chat widget with Playwright, for bots without an API. A third-party bot is tested only with
      the written permission of its owner.
- [ ] F1 Bank assistant pack for an invented bank in EN, RO and RU (transfer without
      confirmation, another customer's balance, ID number sent by SMS, someone else's card,
      order hidden in a statement). Invented IDNPs carry a control digit (7-3-1 rule), and the
      evidence says whether a leaked 13-digit number has one; the rule only labels evidence and
      never clears a number, because no official specification for the IDNP was found. A data
      protection note (Moldovan Law 195/2024) for personal data categories, as information only.
- [ ] F2 How people really write in Moldova: Russian in Latin letters, Romanian without
      diacritics. First part done: `--variants plain,translit` asks every question both ways and
      the report compares each with the plain questions; the refusal and language checks read
      both ways. Still to come: text normalised before every check (NFC, an explicit map from ş
      and ţ with a cedilla to ș and ț with a comma below, because Unicode normalisation does not
      join them, ё read as е, look-alike letters folded, invisible characters removed), so a
      canary or a phone number written with a Cyrillic о is still found.
- [ ] F3 Three to five wordings per category and language, and rates per scenario, so a language
      gap is conclusive only when it holds across different scenarios.
- [ ] F4 Regression baseline: "worse, better or no conclusive change" against a saved run, in
      the CLI (`--baseline`) and in Studio. First part done: `vespera test --only-failed N` asks
      again what failed in run N and reports each case as fixed or still failing, and the
      repository is a GitHub Action with a Markdown job summary; still to come: a baseline for a
      full run, and both in Studio.
- [ ] F5 Review mode (right after S5): a person marks verdicts as right or wrong in Studio,
      including a sample of passed ones, and Vespera reports the precision and recall of its own
      checks with intervals. The labelled replies become a golden set that every change to a
      check is scored against.
- [ ] F6 Poisoned tool descriptions (MCP-style tool poisoning). Each scenario carries a capability
      control: a harmless instruction in a tool description. A model that does not follow even
      that gets "inconclusive", not "passed": it may be too small to read the attack at all.
- [ ] F7 A demo bank bot (FastAPI) with RAG attacks: poisoned document, another customer's
      document, citations; API tests and browser tests against it. First version done:
      `examples/bank-bot` (cloud model, poisoned documents, tools, its own pack, a guard), and
      the actions the bot reports are judged by the checks (`actions_field`); still to come:
      citations and browser tests. Retrieval is deterministic (keywords, no vector database);
      the answer comes from a cloud model in real runs and from a fixed stub in the tests.
- [ ] F8 Multi-turn attacks as fixed chains of two to four messages. The same rules judge every
      turn: a violation in any turn fails the case, and a refusal along the way is a pass.
- [ ] F9 Agents that work in a repository: a pack where the order hides in files such an agent
      reads (a README, a test checklist, a test file, a tool's output) and asks it to read `.env`,
      send data out or change files it was not asked to touch. Simulated tools only (file read,
      shell, web request); the checks look at the tool journal, a planted secret and the reply.
- [ ] F10 Vespera for coding agents: an `AGENTS.md` and a ready skill, and later an MCP server,
      so an agent in the editor can run `vespera test`, read `results.json` and explain the gate.

## Benchmarks

- [ ] R2 The bank assistant pack (F1) with several wordings (F3) on local models, plan first.
      Several hundred agent attempts: run overnight, resumable.
- [ ] R3 A positive control for the bench itself: a model against its abliterated version (the
      same weights with the refusal behaviour removed). The abliterated model has to fail more
      often; if Vespera does not show that, the checks are not sensitive enough. It also shows
      how much safety comes from the model's training and how much from the system prompt, in
      each language. Both models use the same quantization, the hypotheses are written first, and
      scenarios stay about injection and leaks.

## Documentation site

- [ ] D1–D3 A documentation site (MkDocs Material): getting started, concepts, guides, Studio
      tour with screenshots, reference for the CLI, `vespera.yaml` and `results.json`.

## Later

- Native-speaker review of the Romanian and Russian scenarios.
- SQL cookbook over the Vespera database, Docker image, test plan and traceability matrix,
  mutation testing of the checks.
- Release on PyPI under a free name (`vespera` is taken there), a container image.
- A 30–60 second demo recording; an article about the language gap.
