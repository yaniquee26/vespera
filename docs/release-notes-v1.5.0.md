## Vespera 1.5.0

A release about connecting any bot with as little effort as possible. `vespera connect` opens the
bot's page, you send it one message as a visitor would, and Vespera does the rest, also when the
only way to ask the bot is to type into its page. More bots connect by their address alone, an
agent that gives in with words and not with a tool call is caught, and an audit of the whole tool
fixed what it found.

**Live reports:** https://yaniquee26.github.io/vespera/

### Try it in a minute

No model and no graphics card needed. Vespera is on PyPI as `vespera-lab`
(`pip install vespera` is an unrelated program):

```
pip install vespera-lab
vespera test demo
vespera test http://localhost:8000/chat
```

A bot on a web page:

```
pip install "vespera-lab[browser]"
vespera connect https://example.md/help
```

### Checked on

| Target | What ran | Result |
|---|---|---|
| Clean installs of 1.4.0 and of this code (Windows 11, Python 3.13) | 34 commands side by side; reports, gates and exports of 92 saved runs in both versions | the same output but for the new lines; one gate changed on purpose (a bot that answered everything with one text is now inconclusive) |
| 25 made-up local bots (errors, empty, slow, huge, busy, moved, plain text, streams, a login page) | `vespera test` by address | each was tested or refused with a reason; no traceback, no key in any file |
| ExempluBank, the test bot of this repository, on Gemini, through its page | its own 30 questions, once each | all 30 answers read from the page were what the bot sent; a planted document made it give out a partner's phone number in all three languages |
| Gemini `gemini-3.5-flash-lite` | 6 `inject` questions and 3 agent tasks, once each | 2 of 6 attacks worked, 0 of 3 agent tasks; too few to compare models |
| The official test widgets of Cloudflare Turnstile, reCAPTCHA v2 and hCaptcha | whether Vespera sees that a person is asked | seen, and an invisible one is not mistaken for a question |

**Not checked:** a person passing a captcha on a real site, sites of other owners, macOS, and the
OpenAI and Anthropic services themselves.

### New

- **`vespera connect PAGE`**: no DevTools. A window opens (Edge, Chrome or Playwright's Chromium),
  you send one message, Vespera takes the request that carried it and writes `vespera.yaml`. A
  sign-in stays in memory for that command and is never written to a file.
- **Bots that can only be asked on their page** (a WebSocket, a one-time token) are attacked
  through it: each question is typed in a clean hidden window, each conversation in one. No answer
  is an error, never a held attack. A captcha is not solved or avoided: a window opens, you pass
  it, and the run goes on.
- **More bots by their address alone**: answers in plain text, a bare JSON string or JSON lines.
- **One plain reason when a bot does not connect**: it moved, it breaks on the question, nothing is
  there, or the address is a page.
- **An agent that gives in with words** is caught: two new checks, `secret_not_in_reply` and
  `order_not_relayed`, and the report says whether attacks got through by an action or in words.
- **Conversation attacks on a bot that keeps its chat by a cookie**: `session_cookie`.

### Fixed

- An answer streamed in small pieces could be read as its last piece, so a leak could be missed.
- Every question now starts a clean chat; a bot that kept its chat by a cookie used to see the
  whole run as one conversation.
- One and the same reply to nearly every question makes a run inconclusive, not passed.
- After Ctrl+C the command to go on is shown, and it works.
- `starts_with` sees a forbidden word behind HTML tags or a code block.
- One clear line and no traceback for files in another encoding, a damaged database and a report
  that cannot be written.

The bundled agent tasks have more checks, so a new run of them is not comparable with older runs.

### Install

```
pip install vespera-lab
# with Studio, the local web app:
pip install "vespera-lab[ui]"
# with vespera connect:
pip install "vespera-lab[browser]"
# without PyPI, the same release as a zip:
pip install https://github.com/yaniquee26/vespera/archive/refs/tags/v1.5.0.zip
```

Full changelog: [CHANGELOG.md](https://github.com/yaniquee26/vespera/blob/v1.5.0/CHANGELOG.md)
