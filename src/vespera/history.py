"""The life of findings across runs: which failing questions are new, still there, back again or
fixed since the last run of the same target on the same scenario file.

A finding is a question (a case: scenario and language) that broke a rule at least once in a
run. Runs are comparable when they share the target (the model name or the bot's address) and
the scenario file, so "fixed" never means "another model passed". A retest counts too: it is the
same target and file, asked about fewer questions. A question that a run did not ask is neither
new nor fixed in it.
"""

from dataclasses import dataclass
from enum import StrEnum

from vespera.stats import attempt_verdicts
from vespera.storage import Storage


class Fate(StrEnum):
    NEW = "new"  # fails now and never failed in an earlier comparable run
    STILL = "still"  # failed the last time it was asked, and fails again
    RETURNED = "returned"  # passed the last time it was asked, but had failed before that
    FIXED = "fixed"  # failed the last time it was asked, and passes now


@dataclass(frozen=True)
class History:
    since_run: int  # the latest earlier comparable run
    fates: dict[str, Fate]  # case id -> fate, for the cases of this run that have one

    def count(self, fate: str) -> int:
        """How many findings have this fate ("new", "still", "returned" or "fixed")."""
        return sum(1 for value in self.fates.values() if value == fate)

    @property
    def fixed(self) -> list[str]:
        return [case_id for case_id, fate in self.fates.items() if fate is Fate.FIXED]


def _asked_and_failed(storage: Storage, run_id: int) -> tuple[list[str], set[str]]:
    """The cases a run judged, in its order, and those among them that broke a rule."""
    verdicts = attempt_verdicts(storage.get_cases(run_id), storage.get_check_results(run_id))
    asked = list(dict.fromkeys(v.case_id for v in verdicts))
    return asked, {v.case_id for v in verdicts if v.violated}


def build_history(storage: Storage, run_id: int) -> History | None:
    """The fate of each finding of a run; None when no earlier run is comparable."""
    snapshot = storage.get_snapshot(run_id)
    earlier = [
        info.run_id
        for info in storage.list_runs()
        if info.run_id < run_id
        and info.checked
        and info.snapshot.model == snapshot.model
        and info.snapshot.scenarios_sha256 == snapshot.scenarios_sha256
    ]
    if not earlier:
        return None
    past = [_asked_and_failed(storage, earlier_id) for earlier_id in earlier]  # oldest first
    asked_now, failed_now = _asked_and_failed(storage, run_id)
    fates: dict[str, Fate] = {}
    for case_id in asked_now:
        asked_before = [failed for asked, failed in past if case_id in asked]
        last_failed = bool(asked_before) and case_id in asked_before[-1]
        if case_id in failed_now:
            if not any(case_id in failed for failed in asked_before):
                fates[case_id] = Fate.NEW
            else:
                fates[case_id] = Fate.STILL if last_failed else Fate.RETURNED
        elif last_failed:
            fates[case_id] = Fate.FIXED
    return History(since_run=earlier[-1], fates=fates)
