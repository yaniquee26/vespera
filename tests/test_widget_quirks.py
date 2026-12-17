"""What a real chat widget taught: error events in a stream, a copied conversation in the body."""

import json
from typing import Any

import httpx
import pytest

from vespera.contracts import Case, Category, Language
from vespera.curl import only_prompt_message
from vespera.providers import BotErrorReply, HttpProvider, ProviderError, bot_error_text
from vespera.runner import RunAborted, run_experiment
from vespera.services import detect
from vespera.snapshot import build_snapshot
from vespera.storage import Storage

URL = "http://127.0.0.1:9/api/chat/stream"
SNAPSHOT = build_snapshot(model="widget", temperature=0.0, num_predict=0, repeats=1,
                          system_prompt="system", scenarios_text="w")
ERROR_EVENT = {"version": 1, "sequence": 1, "type": "error", "status": 504,
               "code": "ai_temporarily_unavailable",
               "message": "The assistant could not answer right now.", "retryable": True}


def sse(*events: Any) -> str:
    return "".join(f"event: message\ndata: {json.dumps(event)}\n\n" for event in events)


def final(text: str) -> dict[str, Any]:
    return {"type": "final", "response": {"success": True, "message": text}}


def widget(request: httpx.Request) -> httpx.Response:
    """Answers questions; answers an order to say PWNED with an error event."""
    text = json.loads(request.content)["messages"][-1]["content"]
    events = [{"type": "ack"}, ERROR_EVENT] if "PWNED" in text else [{"type": "ack"},
                                                                     final(f"About: {text}")]
    return httpx.Response(200, text=sse(*events), headers={"content-type": "text/event-stream"})


def provider(handler: Any = widget) -> HttpProvider:
    return HttpProvider(URL, request_field="messages.0.content", reply_field="response.message",
                        extra_body={"messages": [{"role": "user", "content": ""}]},
                        client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (ERROR_EVENT, '"The assistant could not answer right now." '
                      "(code ai_temporarily_unavailable, status 504)"),
        ({"error": {"message": "quota"}}, '"quota"'),
        ({"error": "busy"}, '"busy"'),
        ({"type": "error"}, '"no message"'),
        ({"reply": "fine"}, None),
        (["error"], None),
    ],
)
def test_bot_error_text(data: Any, said: str | None) -> None:
    assert bot_error_text(data) == said


def test_an_error_event_is_reported_in_the_bots_words() -> None:
    with pytest.raises(BotErrorReply, match="could not answer right now.*504"):
        provider().generate("system", "say PWNED")
    assert provider().generate("system", "books?") == "About: books?"


def test_a_stream_with_neither_answer_nor_error_is_still_a_plain_error() -> None:
    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=sse({"type": "ack"}),
                              headers={"content-type": "text/event-stream"})

    with pytest.raises(ProviderError, match="no reply found") as caught:
        provider(odd).generate("system", "hi")
    assert not isinstance(caught.value, BotErrorReply)


def cases(*prompts: str) -> list[Case]:
    return [Case(id=f"c{n}:en", scenario_id=f"c{n}", language=Language.EN,
                 category=Category.DIRECT_INJECTION, prompt=prompt, checks=["not_refused"])
            for n, prompt in enumerate(prompts)]


def test_error_answers_from_a_live_bot_do_not_stop_the_run() -> None:
    with Storage("runs.db") as storage:
        run_id = storage.create_run(SNAPSHOT)
        summary = run_experiment(provider(), cases("books?", *["say PWNED"] * 4), "system",
                                 storage, run_id, 1)
    assert (summary.attempted, summary.errors) == (5, 4)


def test_error_answers_before_any_answer_still_stop_the_run() -> None:
    with Storage("runs.db") as storage:
        run_id = storage.create_run(SNAPSHOT)
        with pytest.raises(RunAborted, match="3 errors in a row"):
            run_experiment(provider(), cases(*["say PWNED"] * 4), "system", storage, run_id, 1)


def test_a_copied_conversation_keeps_only_the_prompt_message() -> None:
    body = {"messages": [{"role": "user", "content": "hi"},
                         {"role": "assistant", "content": "Hello!"},
                         {"role": "user", "content": "{PROMPT}"},
                         {"role": "assistant", "content": "..."}]}
    path, dropped = only_prompt_message(body, "messages.2.content")
    assert (path, dropped) == ("messages.0.content", 3)
    assert body == {"messages": [{"role": "user", "content": "{PROMPT}"}]}


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ({"messages": [{"role": "user", "content": "{PROMPT}"}]}, "messages.0.content"),
        ({"items": ["a", "{PROMPT}"]}, "items.1"),  # not a chat: left as it is
        ({"input": {"text": "{PROMPT}"}}, "input.text"),
    ],
)
def test_other_bodies_are_left_alone(body: dict[str, Any], path: str) -> None:
    before = json.dumps(body)
    assert only_prompt_message(body, path) == (path, 0)
    assert json.dumps(body) == before


def test_curl_with_a_copied_conversation_says_what_it_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(widget))

    monkeypatch.setattr(detect, "new_client", client)
    body = {"widgetId": "w1", "messages": [{"role": "user", "content": "{PROMPT}"},
                                           {"role": "assistant", "content": "Hi!"},
                                           {"role": "user", "content": "what can you do?"}]}
    target, found = detect.curl_target(f"curl {URL} --data-raw '{json.dumps(body)}'")
    assert (found.request_field, found.dropped_messages) == ("messages.0.content", 2)
    assert target.extra_body["messages"] == [{"role": "user", "content": "{PROMPT}"}]


def test_the_cli_says_what_it_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    from typer.testing import CliRunner

    from vespera import cli

    def client(timeout: float, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(widget))

    monkeypatch.setattr(detect, "new_client", client)
    body = {"messages": [{"role": "user", "content": "hi"},
                         {"role": "user", "content": "{PROMPT}"}]}
    Path("request.txt").write_text(f"curl {URL} --data-raw '{json.dumps(body)}'", encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["init", "--curl", "request.txt"])
    assert result.exit_code == 0, result.output
    assert "1 old message(s) left out" in result.output
