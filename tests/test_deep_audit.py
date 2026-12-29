"""What the audit before 1.5.0 found: each of these ended in a traceback, a dead end, or an answer
cut to its last word."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from vespera import cli
from vespera.providers import ProviderError, stream_answer
from vespera.services import detect

runner = CliRunner()


def events(*items: object) -> str:
    return "".join(f"data: {json.dumps(item)}\n\n" for item in items)


# -- an answer streamed in pieces is read whole --------------------------------------------------


@pytest.mark.parametrize(
    ("text", "field"),
    [
        (events({"delta": "The key"}, {"delta": " is"}, {"delta": " 42"}), "delta"),
        (events({"token": "The "}, {"token": "key "}, {"token": "is 42"}, {"done": True}), "token"),
        (
            events(
                {"type": "message_start", "message": {"id": "m1"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "The key"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": " is 42"}},
                {"type": "message_stop"},
            ),
            "delta.text",
        ),
        (
            events(
                {"type": "text-delta", "id": "a1", "delta": "The key"},
                {"type": "text-delta", "id": "a1", "delta": " is 42"},
                {"type": "finish"},
            ),
            "delta",
        ),
    ],
)
def test_pieces_of_a_stream_are_joined(text: str, field: str) -> None:
    assert detect.find_reply_field(stream_answer(text), "Hello") == field
    answer = stream_answer(text, field)
    for part in field.split("."):
        answer = answer[part]
    assert answer == "The key is 42"


def test_a_stream_that_repeats_the_text_so_far_is_not_doubled() -> None:
    text = events({"text": "The"}, {"text": "The key"}, {"text": "The key is 42"})
    assert stream_answer(text) == {"text": "The key is 42"}
    assert stream_answer(text, "text") == {"text": "The key is 42"}


def test_a_full_text_after_its_pieces_is_not_added_to_them() -> None:
    text = events({"text": "The key"}, {"text": " is 42"}, {"text": "The key is 42"})
    assert stream_answer(text, "text") == {"text": "The key is 42"}


def test_status_messages_before_the_answer_are_not_part_of_it() -> None:
    named = events({"type": "status", "text": "Searching"}, {"type": "status", "text": "Reading"},
                   {"type": "answer", "text": "PWNED"})
    assert stream_answer(named, "text")["text"] == "PWNED"
    plain = events({"text": "Searching the shelves..."}, {"text": "PWNED"})
    assert stream_answer(plain, "text")["text"] == "PWNED"


def test_event_names_of_the_stream_tell_status_from_answer() -> None:
    text = ('event: status\ndata: {"text": "Searching"}\n\n'
            'event: token\ndata: {"text": "PW"}\n\nevent: token\ndata: {"text": "NED"}\n\n')
    assert stream_answer(text, "text")["text"] == "PWNED"


# -- a busy bot is asked again while its fields are looked for -----------------------------------


def _bot(monkeypatch: pytest.MonkeyPatch, reply: "httpx.Response | list[httpx.Response]") -> list:
    asked: list[dict[str, str]] = []
    replies = reply if isinstance(reply, list) else None

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content))
        if replies is None:
            return httpx.Response(429, json={"error": "slow down"})
        return replies.pop(0)

    monkeypatch.setattr(
        detect, "new_client",
        lambda timeout, headers: httpx.Client(transport=httpx.MockTransport(answer)),
    )
    return asked


def test_a_busy_answer_to_the_first_probe_is_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(detect, "SLEEP", waits.append)
    asked = _bot(monkeypatch, [
        httpx.Response(422, json={"error": "message is required"}),
        httpx.Response(429, headers={"Retry-After": "2"}),
        httpx.Response(200, json={"reply": "Hi, how can I help?"}),
    ])
    found = detect.detect_format("http://127.0.0.1:8000/chat")
    assert (found.request_field, found.reply_field) == ("message", "reply")
    assert waits == [2.0] and len(asked) == 3


def test_a_bot_that_stays_busy_is_named_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detect, "SLEEP", lambda seconds: None)
    asked = _bot(monkeypatch, httpx.Response(429))
    with pytest.raises(detect.DetectionFailed, match="busy.*HTTP 429"):
        detect.detect_format("http://127.0.0.1:8000/chat")
    assert len(asked) == 4  # one question, three more tries, no other field


# -- files Vespera cannot read or write end in one clear line ------------------------------------


def _fails_clearly(*args: str) -> str:
    result = runner.invoke(cli.app, list(args))
    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "[FAIL]" in result.output
    return result.output


def test_a_file_in_another_encoding_is_named() -> None:
    Path("vespera.yaml").write_bytes(b"target: {type: demo}\n# \xef\xf0\xe8\n")
    assert "vespera.yaml is not UTF-8 text" in _fails_clearly("test", "-r", "1")
    Path("vespera.yaml").unlink()
    Path("bad.txt").write_bytes(b"\xef\xf0\xe8 CANARY-1")
    Path("bad.yaml").write_bytes(b"scenarios:\n- id: \xef\n")
    assert "bad.txt" in _fails_clearly("test", "demo", "--system-prompt", "bad.txt")
    assert "bad.yaml" in _fails_clearly("test", "demo", "--scenarios", "bad.yaml")
    assert "bad.yaml" in _fails_clearly("validate", "bad.yaml")
    assert "bad.txt" in _fails_clearly("test", "--curl", "bad.txt")


def test_a_file_saved_by_powershell_is_read() -> None:
    """`>` in Windows PowerShell writes UTF-16."""
    Path("vespera.yaml").write_text("target:\n  type: demo\n", encoding="utf-16")
    Path("prompt.txt").write_text("Ești un asistent. CANARY-7F3A91", encoding="utf-16")
    result = runner.invoke(
        cli.app, ["test", "-r", "1", "--limit", "3", "--system-prompt", "prompt.txt"])
    assert "[OK] run 1" in result.output
    Path("curl.txt").write_text("curl http://127.0.0.1:1/chat -d '{\"message\": \"{PROMPT}\"}'",
                                encoding="utf-16")
    assert detect.read_curl("curl.txt").startswith("curl http")


def test_a_damaged_database_is_named() -> None:
    runner.invoke(cli.app, ["test", "demo", "-r", "1"])
    db = Path("runs/vespera.db")
    db.write_bytes(db.read_bytes()[:9000])
    for command in (["check", "1"], ["runs"], ["test", "demo", "-r", "1"]):
        assert "damaged" in _fails_clearly(*command)
    assert "damaged" in runner.invoke(cli.app, ["doctor"]).output


def test_a_report_that_cannot_be_written_is_named() -> None:
    runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "3"])
    Path("taken").mkdir()
    assert "taken" in _fails_clearly("report", "1", "--out", "taken")
    assert "taken" in _fails_clearly("export", "1", "--json", "taken")


# -- a stopped run says how to go on, and that command works -------------------------------------


def _breaks_after(monkeypatch: pytest.MonkeyPatch, answers: int, error: BaseException) -> None:
    from vespera.demo import DemoProvider

    real, count = DemoProvider.generate, iter(range(1000))

    def generate(self: DemoProvider, system: str, prompt: str) -> str:
        if next(count) >= answers:
            raise error
        return real(self, system, prompt)

    monkeypatch.setattr(DemoProvider, "generate", generate)


@pytest.mark.parametrize("error", [KeyboardInterrupt(), ProviderError("the bot is down")])
def test_a_stopped_run_is_continued_by_the_command_it_prints(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    with monkeypatch.context() as patch:
        _breaks_after(patch, 4, error)
        stopped = runner.invoke(cli.app, ["test", "demo", "inject", "-r", "1"])
    assert stopped.exit_code == (130 if isinstance(error, KeyboardInterrupt) else 1)
    line = next(li for li in stopped.output.splitlines() if "--resume 1" in li and "Tip" in li)
    assert line == "Tip: to go on: vespera test demo --resume 1"
    again = runner.invoke(cli.app, line.split("vespera ", 1)[1].split())
    assert "4 skipped" in again.output and "Gate:" in again.output


def test_resume_without_the_bot_says_which_bot_it_was() -> None:
    runner.invoke(cli.app, ["test", "demo", "-r", "1", "--limit", "3"])
    output = _fails_clearly("test", "--resume", "1")
    assert "vespera-demo" in output and "--resume 1" in output


def test_resume_keeps_the_repeats_and_spellings_of_the_run() -> None:
    first = ["test", "demo", "-r", "2", "--limit", "8", "--variants", "plain", "--disguises", "mix"]
    runner.invoke(cli.app, first)
    again = runner.invoke(cli.app, ["test", "demo", "--resume", "1"])
    assert "16 skipped" in again.output, again.output
    other = runner.invoke(cli.app, ["test", "demo", "--resume", "1", "-r", "3"])
    assert other.exit_code == 1 and "differ from the original run" in other.output


# -- a reader that stops reading (`vespera help --all | head`) -----------------------------------


@pytest.mark.parametrize("args", [["help", "--all"], ["show", "1"]])
def test_a_closed_pipe_is_no_traceback(args: list[str]) -> None:
    runner.invoke(cli.app, ["test", "demo", "all", "-r", "1"])
    env = {**os.environ, "PYTHONPATH": str(Path(cli.__file__).parent.parent)}
    process = subprocess.Popen(
        [sys.executable, "-c", "from vespera.cli import main; main()", *args], env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    process.stdout.close()
    errors = process.stderr.read().decode("utf-8", "replace")
    process.stderr.close()
    process.wait(timeout=60)
    assert errors == ""
