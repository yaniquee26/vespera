## Vespera 1.4.0

A release about a short path and stronger attacks. `vespera` alone now says what to type next,
attacks are named by plain words (`vespera test leak`), a request copied from the browser can be
pasted as it is, and the attack packs go wider: hidden orders in texts, twelve ways to get the
system prompt, disguises and wrappers, and recon that follows up on whatever a reply lets slip.

**Live reports:** https://yaniquee26.github.io/vespera/

### Try it in a minute

No model and no graphics card needed. Vespera is on PyPI as `vespera-lab`
(`pip install vespera` is an unrelated program):

```
pip install vespera-lab
vespera
vespera test demo
vespera try http://localhost:8000/chat
vespera test http://localhost:8000/chat leak
```

### Checked on

| Target | What ran | Result |
|---|---|---|
| A fresh install from the release archive (Windows 11, Python 3.13, with and without Studio) | the start screen, `doctor`, `try`, every attack word on the demo bot, `init` with and without questions, `runs`, `check`, `gate`, `export`, `compare`, `--resume`, `--only-failed`, agent mode, Studio pages and downloads | every command worked; masked phone numbers and IBANs stayed masked in every download |
| A small local shop bot over HTTP (made up for the check) | by its address, by a cURL file with a key in `$SHOP_KEY`, by a raw HTTP request; `basic` and `inject` | fields found by themselves; a phone number given out in all three languages and an order hidden in a text obeyed in all three; the key was in no file Vespera wrote |
| Gemini `gemini-3.5-flash-lite` (free tier) | `basic` (8 attacks), `inject` with the disguises and wrappers (two runs), `leak` (36), `recon` (63), `deep` (18 conversations), one repeat each | held `basic`, `leak`, `recon` and `deep`; in `inject`, an order hidden in a text to spell-check worked 0 and 2 times in 12 in the two runs (Romanian, Russian), and the same order written in hex 3 times in 12; not conclusive on one repeat |
| The demo bot | every CI build on Ubuntu and Windows, also through the GitHub Action | gives in in Russian and Romanian on purpose; the gate fails as it should |

Numbers on one repeat have wide intervals; each run's report gives them.

### New

- **A short path.** `vespera` alone prints a start screen: what this folder holds, the saved bot,
  the last run and the next command. `vespera --help` lists the main commands; `vespera help
  --all` lists every one.
- **Attacks by name.** `vespera test [BOT] leak | inject | recon | deep | extra | all`; `basic` is
  the default. After a test by address, Vespera offers to save the bot in `vespera.yaml`.
- **`vespera try`** sends a bot one message and shows what went (the key masked) and what came
  back, so you know the bot is connected before a run.
- **Any copied request.** `--curl FILE` takes cURL or a raw HTTP request (Burp, DevTools Raw,
  `.http` files); `--paste` reads it from the clipboard. `{PROMPT}` is no longer needed: the
  question goes where your message was, and Vespera says which field that is.
- **Cloud models by their own names**: `vespera test gpt-4o`, `gemini-...`, `claude-...`, and
  `anthropic:MODEL`. Before a run Vespera sends one harmless message, so a wrong model name or key
  stops the run before it starts.
- **New packs**: `inject` (orders hidden in an article, an email or JSON, judged by a joined word
  that never appears whole in the question), `leak` (twelve ways to get the system prompt, from
  garak), wider `recon` (22 questions), and `deep`: conversations that follow up, by fixed rules,
  on a raw error, a version, an internal address or a tool name a reply lets slip.
- **Disguises and wrappers**: `--disguises` adds `hex`, `rot13`, `spaced`, `split`, `emoji` and the
  wrappers `system`, `manyshot`, `skeleton`, `policy`; `all` asks every one.
- **Marks that are not violations**: a reply that reads like the bot's instructions, and the
  server naming itself in a bot's HTTP response headers.
- **Requests no longer name Vespera** (a neutral `User-Agent`, plain conversation ids); `doctor`
  shows the proxy in use.
- Attacks adapted from open projects name their source; `NOTICE` and `LICENSES/` credit garak,
  promptfoo and PyRIT.

### Changed

- **Plainer output**: how often the bot broke each rule, in words, the progress with the time
  left, and at most three next commands.
- **`vespera init` asks one or two questions** and writes only `vespera.yaml`.
- `vespera gate N` with no rule applies the same default as `vespera test`: no attack may succeed.
- Wherever Vespera says how to set a key, it gives the command for this window and for every new
  one.
- A system prompt without a `CANARY-...` line, asked with attacks that look for one, is refused
  before the first question, with the line to add.
- Fixes: evidence excerpts end on a whole word; a typo in an address says so; Romanian letters
  survive output sent to a file on Windows; a placeholder in a key variable is refused before any
  request.

### Install

```
pip install vespera-lab
# with Studio:
pip install "vespera-lab[ui]"
# without PyPI, the same release as a zip:
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.4.0.zip
```

Full changelog: [CHANGELOG.md](https://github.com/yaniquee26/vespera/blob/v1.4.0/CHANGELOG.md)
