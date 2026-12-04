"""One background check at a time, with progress Studio can poll and a way to stop it.

Only one run at a time: the target is often a single local GPU, and two runs would also make
their timings meaningless. The work itself is `services.launch.start_check`; this module only
runs it on a thread and remembers how far it got.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace

from vespera.services.errors import ServiceError, TargetUnreachable
from vespera.services.launch import CheckRequest, RunCancelled, start_check
from vespera.workspace import Workspace

# How work is started: a real thread in Studio, a plain call in tests.
Spawn = Callable[[Callable[[], None]], None]


def spawn_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="vespera-check", daemon=True).start()


class JobBusy(Exception):
    """A check is already running."""


@dataclass(frozen=True)
class JobState:
    state: str = "idle"  # idle | running | stopping | finished | cancelled | failed
    request: CheckRequest | None = None
    run_id: int | None = None
    done: int = 0
    total: int = 0
    errors: int = 0
    message: str | None = None  # why it failed or stopped
    tip: str | None = None

    @property
    def active(self) -> bool:
        return self.state in ("running", "stopping")

    @property
    def percent(self) -> int:
        return round(100 * self.done / self.total) if self.total else 0


class CheckJobs:
    """Holds the state of the one check that runs, or ran last."""

    def __init__(self, spawn: Spawn = spawn_thread) -> None:
        self._spawn = spawn
        self._lock = threading.Lock()
        self._state = JobState()
        self._stop = threading.Event()

    def current(self) -> JobState:
        with self._lock:
            return self._state

    def _update(self, **changes: object) -> None:
        with self._lock:
            self._state = replace(self._state, **changes)  # type: ignore[arg-type]

    def start(self, space: Workspace, request: CheckRequest, resume: int | None = None) -> None:
        with self._lock:
            if self._state.active:
                raise JobBusy("a check is already running")
            self._state = JobState(state="running", request=request, run_id=resume)
            self._stop.clear()
        self._spawn(lambda: self._work(space, request, resume))

    def stop(self) -> None:
        with self._lock:
            if not self._state.active:
                return
            self._state = replace(self._state, state="stopping")
            self._stop.set()

    def _work(self, space: Workspace, request: CheckRequest, resume: int | None = None) -> None:
        def started(run_id: int, resumed: bool, cases: int, repeats: int) -> None:
            self._update(run_id=run_id, total=cases * repeats)

        def progress(done: int, total: int, case_id: str, repeat: int, error: str | None) -> None:
            state = self.current()
            self._update(done=done, total=total, errors=state.errors + (error is not None))

        try:
            run_id = start_check(
                space, request, on_start=started, on_progress=progress,
                should_stop=self._stop.is_set, resume=resume,
            )
        except RunCancelled as exc:
            self._update(state="cancelled", message=str(exc))
        except TargetUnreachable as exc:  # the run was removed: no link to it
            self._update(state="failed", message=str(exc), tip=exc.tip, run_id=None)
        except ServiceError as exc:
            self._update(state="failed", message=str(exc), tip=exc.tip)
        except Exception as exc:  # noqa: BLE001 - the page must say something went wrong
            self._update(state="failed", message=f"{type(exc).__name__}: {exc}")
        else:
            self._update(state="finished", run_id=run_id)
