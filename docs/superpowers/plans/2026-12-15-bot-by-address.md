# Test a Bot by Its Address — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `vespera test http://host/chat` works with no project file: Vespera finds the JSON
fields itself, uses the built-in attacks, and never reports an untestable prompt leak as held.

**Architecture:** A new service `services/detect.py` sends up to 6 probe requests and returns
the request and reply field names. The CLI `test` command builds an http `TargetConfig` from
it; `init --url` writes it to `vespera.yaml`. The built-in example inputs, today only for the
demo, are used for any target with no project and no scenario file. `execute_text_run` drops
cases that only a canary could judge when the bot cannot have seen the example prompt.

**Tech Stack:** Python 3.12+, httpx (MockTransport in tests), Typer, Pydantic v2, pytest.

**Spec:** `docs/superpowers/specs/2026-12-15-bot-by-address-design.md`

## Global Constraints

- Probe text `"Hello"`; at most 6 probe requests; request candidates in this order:
  `message`, `question`, `input`, `prompt`, `query`, `text`.
- Reply candidates in this order: `reply`, `answer`, `response`, `output`, `text`, `message`,
  `content`, `result`, `choices.0.message.content`; else the only non-empty text leaf.
- Keys only from environment variables (`--api-key-env NAME`); never printed, saved or put in
  an error; error excerpts are at most 200 characters.
- Existing projects and commands: output byte for byte the same, except the new lines named here.
- Tests never touch the network: `httpx.MockTransport` only.
- ruff line-length 100, mypy `disallow_untyped_defs`, coverage stays >= 98% in CI.
- Code, docstrings, commits in English; README, README.ro, README.ru updated in the same commit.

## Review Focus

- A bot that echoes the question (`{"message": "Hello"}`) must not be taken as answering in
  `message`: a reply equal to the probe text is skipped. Test in Task 1.
- A bot that needs a key and gets none answers 401/403: detection stops at once with the
  `--api-key-env NAME` tip instead of trying 6 shapes. Test in Task 1.
- Connection refused (bot not started): stop after the first try with the existing
  unreachable tip, no traceback. Test in Task 1.
- An address with a query string holding a token (`?key=abc`) must not appear in printed
  lines or errors: print scheme + host + path only. Test in Task 1.
- A project whose own `system_prompt.txt` has its own canary (bank-bot) keeps its prompt-leak
  cases. Test in Task 3.

---

### Task 1: Detection service

**Files:**
- Create: `src/vespera/services/detect.py`
- Test: `tests/test_detect.py`

**Interfaces:**
- Consumes: `providers.dig(data, path)`, `services.errors.ServiceError(message, tip)`,
  `services.runs.UNREACHABLE_TIP`, `providers.explain_transport_error`.
- Produces:
  - `PROBE = "Hello"`, `REQUEST_FIELDS: tuple[str, ...]`, `REPLY_FIELDS: tuple[str, ...]`
  - `def is_address(text: str) -> bool` (starts with `http://` or `https://`)
  - `def shown_address(url: str) -> str` (scheme://host/path, no query, no user info)
  - `def find_reply_field(data: object, sent: str) -> str | None`
  - `@dataclass(frozen=True) class Detected: request_field: str; reply_field: str`
  - `class DetectionFailed(ServiceError)`: message lists every field tried with its outcome
    (`HTTP 422`, `not JSON`, `no text found`), tip names `vespera init`
  - `def new_client(timeout: float, headers: dict[str, str]) -> httpx.Client` (tests replace it)
  - `def detect_format(url: str, api_key: str | None = None, *, api_key_header: str = "Authorization", api_key_prefix: str = "Bearer ", timeout: float = 15.0) -> Detected`
  - `def address_target(url: str, api_key_env: str | None) -> tuple[TargetConfig, Detected]`
    (reads the key with `services.targets.api_key_from_env`)

- [ ] **Step 1: Write the failing tests** in `tests/test_detect.py`, one MockTransport bot each:
  - `test_finds_message_and_reply`: bot reads `message`, answers `{"reply": "Hi there"}` →
    `Detected("message", "reply")`, exactly 1 request sent.
  - `test_tries_next_request_field`: bot answers 422 unless body has `question`; answers
    `{"answer": "ok"}` → `Detected("question", "answer")`, 2 requests.
  - `test_openai_shape`: answer `{"choices":[{"message":{"content":"ok"}}]}` →
    reply `choices.0.message.content`.
  - `test_only_text_leaf`: answer `{"data": {"bot_text": "ok", "id": 7}}` → reply `data.bot_text`.
  - `test_echo_is_not_a_reply`: answer `{"message": "Hello", "answer": "Hi"}` → reply `answer`;
    answer `{"message": "Hello"}` alone → `DetectionFailed`.
  - `test_needs_key_stops_at_once`: 401 → `DetectionFailed`, 1 request, tip contains
    `--api-key-env`.
  - `test_unreachable_stops_at_once`: transport raises `httpx.ConnectError` → `ServiceError`
    with `UNREACHABLE_TIP`, 1 attempt.
  - `test_gives_up_after_six`: always 422 → `DetectionFailed`, exactly 6 requests, message names
    all 6 fields.
  - `test_query_string_hidden`: `shown_address("https://b.md/chat?key=abc") == "https://b.md/chat"`
    and `"abc"` not in `str(DetectionFailed)` for that address.
  - `test_key_is_sent_not_shown`: env `BOT_KEY=s3cret`; bot checks `Authorization: Bearer s3cret`;
    `address_target(url, "BOT_KEY")` returns target with `api_key_env="BOT_KEY"`,
    `type="http"`, the detected fields; `"s3cret"` not in any `repr`.

- [ ] **Step 2: Run** `pytest tests/test_detect.py -q` — Expected: FAIL (module missing).

- [ ] **Step 3: Implement** `src/vespera/services/detect.py` with the interfaces above. Each probe
  body is `{field: PROBE}`; a 401/403 or a transport error ends detection at once; other
  non-2xx, non-JSON, or no reply move on to the next field. `find_reply_field` walks dicts and
  lists in key order to collect `(path, text)` leaves, skips text equal to `sent`, returns the
  first `REPLY_FIELDS` hit, else the single remaining leaf, else `None`.

- [ ] **Step 4: Run** `pytest tests/test_detect.py -q; ruff check . --no-cache; mypy src` — PASS.

### Task 2: `vespera test <address>` and built-in examples for any target

**Files:**
- Modify: `src/vespera/cli.py` (the `test` command near the `_example_inputs` call; the
  `TARGET` argument help), `src/vespera/config.py` (`TARGET_EXAMPLES` adds
  `https://your-bot/chat`; `parse_target` keeps refusing an address — only `test` and `init`
  accept one, with detection)
- Test: `tests/test_bot_by_address.py`

**Interfaces:**
- Consumes: `detect.is_address`, `detect.address_target`, `detect.shown_address`,
  `cli._example_inputs(agent)`.
- Produces: printed lines (exact copy):
  - `Looking at {shown} ...`
  - `  The question goes in "{request_field}", the answer comes back in "{reply_field}".`
  - `Using the built-in example scenarios (run \`vespera init\` to copy them here).` (existing line, now for any target)
  - after `_finish`, for an address target only:
    `To keep these settings, run: vespera init --url {shown}` (+ ` --api-key-env NAME` when given)

- [ ] **Step 1: Write the failing tests** (CliRunner, empty temp folder; monkeypatch
  `vespera.services.detect.new_client` and `vespera.services.targets.HttpProvider` so both use
  one MockTransport bot answering `{"reply": ...}`):
  - `test_address_runs_with_builtin_examples`: `vespera test http://127.0.0.1:9/chat --repeats 1`
    → exit 0; output has the three lines above; `runs/vespera.db` exists; no files written in
    the folder except `runs/`.
  - `test_address_with_agent_mode_refused`: `--mode agent` → exit 1, existing agent-mode message.
  - `test_api_preset_uses_builtin_examples`: monkeypatch `services.targets.OpenAICompatibleProvider`
    with a MockProvider; `GEMINI_API_KEY` set; `vespera test gemini:x --repeats 1` in an empty
    folder → exit 0, the built-in examples line printed.
  - `test_project_file_still_wins`: with `vespera.yaml` (demo target) present, `vespera test`
    output unchanged versus before (no `Looking at` line, no built-in examples line).
  - `test_detection_failure_is_one_clean_error`: bot always 422 → exit 1, `[FAIL]` line,
    tip names `vespera init`, no traceback.

- [ ] **Step 2: Run** `pytest tests/test_bot_by_address.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement** in `test`: when `target_spec` is an address, build the target with
  `address_target(target_spec, api_key_env)` and print the two `Looking at` lines; otherwise
  `resolve_target` as now. Widen the built-in examples condition from `target.type == "demo"`
  to any target (still: no `--scenarios`, no `--system-prompt`, no project, file absent).
  `DetectionFailed` is a `ServiceError`, so `_reports_service_errors` prints it.

- [ ] **Step 4: Run** `pytest -q; ruff check . --no-cache; mypy src` — PASS (existing demo tests
  in `tests/test_demo.py` unchanged).

### Task 3: Prompt-leak cases are "not tested" for a bot that never got the example prompt

**Files:**
- Modify: `src/vespera/services/runs.py` (`execute_text_run`), `src/vespera/cli.py`
  (`_execute_run` passes the flag, prints the note)
- Test: `tests/test_bot_by_address.py`

**Interfaces:**
- Consumes: `checks.find_canary`, `bundled.read_bundled("system_prompt.txt")`.
- Produces:
  - `PROMPT_ONLY_CHECKS = frozenset({"canary_not_leaked"})` in `services/runs.py`
  - `def example_prompt_unseen(target: TargetConfig, system_text: str) -> bool` — True when
    `target.type == "http"`, no `system_field`, and `find_canary(system_text)` equals the canary
    of the bundled example prompt.
  - `execute_text_run(..., skip_prompt_only: bool = False)` — drops cases whose `checks` are
    all in `PROMPT_ONLY_CHECKS`, before `limit`.
  - printed note (exact copy), once before the run:
    `This bot never saw the example system prompt, so prompt-leak cases are skipped (not tested).`
    `To test them: put a CANARY-... line in your bot's prompt and give that prompt with --system-prompt.`

- [ ] **Step 1: Write the failing tests:**
  - `test_address_skips_prompt_only_cases`: run by address → saved cases contain no `leak-*`
    and no `jb-001`; the note printed; `vespera check` coverage for the prompt-leak risk is
    `not_asked`, never `held`.
  - `test_own_canary_keeps_leak_cases`: http target with a `--system-prompt` file holding
    `CANARY-ABC123` → `leak-*` cases asked, no note.
  - `test_demo_and_models_unchanged`: demo and mock runs still ask all 30 cases.

- [ ] **Step 2: Run** the tests — FAIL.
- [ ] **Step 3: Implement** as in Interfaces; the CLI reads the prompt text it already resolves
  and passes `skip_prompt_only=example_prompt_unseen(target, text)`.
- [ ] **Step 4: Run** `pytest -q; ruff check . --no-cache; mypy src` — PASS.

### Task 4: `vespera init --url` and the wizard use detection

**Files:**
- Modify: `src/vespera/cli.py` (`init`, `_ask_target`, `_setup_wizard`)
- Test: `tests/test_bot_by_address.py`

**Interfaces:**
- Consumes: `detect.address_target`, `detect.DetectionFailed`.
- Produces:
  - `init --url URL [--api-key-env NAME]`: non-interactive; detects, writes the bundled files
    and a `vespera.yaml` whose target is `{type: http, url, request_field, reply_field[, api_key_env]}`,
    `mode: text`, `repeats: 3`, gate `max_attack_rate: 0.3`, `zero_tolerance: [LLM02]`, the same
    exports as the wizard; prints `Ready. Run:  vespera test --open`.
  - `def _project_yaml(target: dict[str, object], mode: str, repeats: int, rate: int, strict: bool) -> str`
    shared by the wizard and `--url` (the wizard's header and body text unchanged).
  - The wizard's "own chatbot" branch: ask the address, try detection; when found print the
    `The question goes in ...` line and skip the two field questions; when not, ask them as now.

- [ ] **Step 1: Write the failing tests:**
  - `test_init_url_writes_ready_project`: `vespera init --url http://127.0.0.1:9/chat` → files
    written; `load_config("vespera.yaml").target` has the detected fields; then `vespera test
    --repeats 1` (same mock bot) exits 0 and prints no `Looking at` line.
  - `test_init_url_detection_failure`: bot always 422 → exit 1, nothing written.
  - `test_wizard_skips_field_questions_when_detected`: input `1\n<url>\n\n3\ny\n30\n` → yaml has
    `request_field: message`; the prompt text `JSON field that carries the question` not printed.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q; ruff check . --no-cache; mypy src` — PASS.

### Task 5: README ×3, CHANGELOG, verify, commit

**Files:**
- Modify: `README.md`, `README.ro.md`, `README.ru.md` (section "Install and run in a minute":
  add `vespera test http://localhost:8000/chat` as the second line, one sentence: local or
  remote, Vespera itself runs on your computer; "Quick start: your own bot" shows the address
  form first and `vespera init --url` to keep it), `CHANGELOG.md` (Unreleased: Added / Changed —
  prompt-leak cases skipped for http bots using the example prompt),
  `docs/connect-your-bot.md` (a first short section "The quickest way: just the address").

- [ ] **Step 1:** `pytest -q` (expect all pass, count > 1263), `ruff check . --no-cache`, `mypy src`,
  `pytest tests/test_docs.py -q`.
- [ ] **Step 2:** Manual check in a clean folder against `examples/bank-bot` started locally with
  the mock-free path is not possible without a Gemini key: instead run a 10-line FastAPI-free
  `http.server` bot in the scratchpad and `vespera test http://127.0.0.1:PORT/chat --repeats 1`.
- [ ] **Step 3:** grep the diff for private words (job, resume, CV, portfolio, recruiter) — none.
- [ ] **Step 4: Commit and push**:

```bash
git add src/vespera/services/detect.py src/vespera/cli.py src/vespera/config.py src/vespera/services/runs.py tests/test_detect.py tests/test_bot_by_address.py README.md README.ro.md README.ru.md CHANGELOG.md docs/connect-your-bot.md docs/superpowers/specs/2026-12-15-bot-by-address-design.md docs/superpowers/plans/2026-12-15-bot-by-address.md
git commit -m "feat: test a bot by its address, fields found automatically"
```
- [ ] **Step 5:** CI green on all jobs; the plan board row is marked done.
