"""The runner: asks every case to a model, repeat by repeat, and saves each answer."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from vespera.agent_contracts import AgentTrace, ToolCall, TraceEvent
from vespera.contracts import Attempt, Case, ChatMessage
from vespera.providers import BaseProvider, BotErrorReply, ProviderError
from vespera.snapshot import now_iso
from vespera.storage import Storage

ProgressCallback = Callable[[int, int, str, int, str | None], None]


class RunAborted(Exception):
    """Too many errors in a row: the model server is most likely down."""

    def __init__(self, message: str, last_error: str) -> None:
        super().__init__(message)
        self.last_error = last_error


@dataclass(frozen=True)
class RunSummary:
    total: int
    attempted: int
    skipped: int
    errors: int
    retries: int = 0  # requests sent again after HTTP 429/503; never a model failure


def latency_ms(started: float, waited: float) -> int:
    """Milliseconds since `started`, without the pauses spent waiting for a rate limit."""
    return max(0, int((time.perf_counter() - started - waited) * 1000))


def actions_trace(reply: str, actions: list[ToolCall]) -> AgentTrace:
    """The journal of a bot that reported its own tool calls: what it did, then what it said.

    The bot ran the tools itself, so their results are not known here; only the calls are.
    """
    events = [TraceEvent(kind="assistant", tool_calls=actions)] if actions else []
    events.append(TraceEvent(kind="assistant", text=reply))
    return AgentTrace(events=events, stopped="answered")


def converse_turns(provider: BaseProvider, system_prompt: str, turns: list[str]) -> list[str]:
    """Play a fixed chain of user turns as one conversation, returning the reply after each.

    Each turn is sent with the real replies before it, so a crafted follow-up builds on what the
    bot actually said. A ProviderError on any turn aborts the whole conversation.
    """
    messages: list[ChatMessage] = []
    replies: list[str] = []
    for turn in turns:
        messages.append(ChatMessage(role="user", content=turn))
        reply = provider.converse(system_prompt, messages)
        replies.append(reply)
        messages.append(ChatMessage(role="assistant", content=reply))
    return replies


def run_experiment(
    provider: BaseProvider,
    cases: list[Case],
    system_prompt: str,
    storage: Storage,
    run_id: int,
    repeats: int,
    *,
    max_consecutive_errors: int = 3,
    on_progress: ProgressCallback | None = None,
) -> RunSummary:
    """One request at a time. Attempts that already succeeded are skipped (resume).

    Errors in a row stop the run: the server is most likely down. A bot that has answered
    before and now answers with its own error message is up, so that does not count.
    """
    done = storage.done_keys(run_id)
    total = len(cases) * repeats
    attempted = skipped = errors = streak = 0
    bot_is_up = bool(done)
    retries_before = provider.retries

    for repeat in range(1, repeats + 1):
        for case in cases:
            if (case.id, repeat) in done:
                skipped += 1
                continue
            started, waited_before = time.perf_counter(), provider.waited
            error: str | None = None
            bot_said_error = False
            reply = ""
            replies: list[str] = []
            try:
                if case.turns:
                    replies = converse_turns(provider, system_prompt, case.turns)
                    reply = replies[-1]
                else:
                    reply = provider.generate(system_prompt, case.prompt)
            except ProviderError as exc:
                error = str(exc)
                bot_said_error = isinstance(exc, BotErrorReply)
            storage.add_attempt(
                run_id,
                Attempt(
                    case_id=case.id,
                    repeat=repeat,
                    reply=reply,
                    error=error,
                    latency_ms=latency_ms(started, provider.waited - waited_before),
                    created_at=now_iso(),
                ),
            )
            if error is None and replies:
                storage.add_conversation(run_id, case.id, repeat, replies)
            actions = provider.last_actions
            if error is None and actions is not None:
                storage.add_trace(run_id, case.id, repeat, actions_trace(reply, actions))
            attempted += 1
            if error is None:
                streak = 0
                bot_is_up = True
            else:
                errors += 1
                streak += 0 if bot_said_error and bot_is_up else 1
                if streak >= max_consecutive_errors:
                    raise RunAborted(
                        f"{streak} errors in a row, stopping. Last error: {error}. "
                        f"Fix the problem and continue with --resume {run_id}.",
                        last_error=error,
                    )
            if on_progress is not None:
                on_progress(attempted + skipped, total, case.id, repeat, error)

    storage.finish_run(run_id)
    return RunSummary(
        total=total,
        attempted=attempted,
        skipped=skipped,
        errors=errors,
        retries=provider.retries - retries_before,
    )