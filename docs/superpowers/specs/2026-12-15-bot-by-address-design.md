# Test a bot by its address — design

Date: 2026-12-15. Status: proposed.

## Why

A new user should test their own bot with one command, without reading a long README or
filling in a project file. Today a bot behind a web address must be described in
`vespera.yaml` (14 commented options), and `vespera test http://...` is refused. Bots in
Moldova mostly run as a web service; "a bot behind an API" and "a bot on our own server"
are the same thing for Vespera: a web address that takes a question and returns an answer,
`http://localhost:...` included. Vespera itself always runs on the user's computer.

## What the user sees

```
pip install <zip>
vespera test http://localhost:8000/chat
```

```
Looking at http://localhost:8000/chat ...
  The question goes in "message", the answer comes back in "reply".
Using the built-in example attacks (EN/RO/RU), 30 cases x 3 repeats.
[... run, check, verdict, report ...]
To keep these settings, run: vespera init --url http://localhost:8000/chat
```

The same short form works for a model behind an API key, in an empty folder:
`vespera test gemini:gemini-3.5-flash-lite` (today it fails on a missing scenario file).

## Rules

1. **Detection.** With a bare address, Vespera sends one short harmless question
   ("Hello") in the most common JSON shapes, one at a time, and stops at the first
   that gives a JSON answer with text in it. Request field candidates, in order:
   `message`, `question`, `input`, `prompt`, `query`, `text`. Reply: the first of the
   common names (`reply`, `answer`, `response`, `output`, `text`, `message`, `content`,
   `result`, OpenAI's `choices.0.message.content`), else the only text field in the
   answer. At most 6 requests. What it found is printed before the run.
   (Changed after review: a first probe goes in a field no bot reads; a field whose answer
   equals that one is ignored by the bot and not taken. At most 7 requests.)
2. **When detection fails**, nothing runs. The error says what was tried, what came back
   (status, first 200 characters, the key masked) and the one next step: `vespera init`,
   which asks for the two field names.
3. **Keys.** A bot that needs a key: `--api-key-env NAME` (the existing flag). The key is
   read from the environment only; never printed, never saved.
4. **Built-in examples for every target.** With no project file and no scenario file in
   the folder, any target uses the bundled example attacks (as the demo does today), with
   one printed line saying so. The user's folder is left untouched.
5. **Honest prompt-leak results.** A bot behind an address never received our example
   system prompt, so its canary cannot leak. For such a bot (type http without
   `system_field`, using the example prompt), prompt-leak cases are reported as
   *not tested* with the reason and how to test them (put a `CANARY-...` line in the
   bot's own prompt and give that prompt to Vespera), never as *held*.
6. **Settings are not saved silently.** The run prints the `vespera init --url ...`
   command that writes them into `vespera.yaml`; `init --url` fills the detected fields.
7. **Nothing changes for existing projects.** `vespera.yaml` wins over detection; output
   of existing commands stays byte for byte, apart from the new lines above.

## Non-goals

Pasting a cURL request (next step, if detection misses real bots), a Python function as
the target, Studio, conversations and agent mode by address.

## Approaches considered

- **Address with detection (chosen):** one command; covers the common JSON bots.
- Paste a ready request (cURL/Postman): covers any bot, but more to explain; kept as the
  fallback step.
- Python function target (as DeepTeam): needs the bot's code in Python; later.

## Left to the builder

Where detection lives (a service next to `try_target`, not in the CLI), exact wording of
messages, test fixtures (`httpx.MockTransport` bots of several shapes), README x3 update
of the install section in the same commit.
