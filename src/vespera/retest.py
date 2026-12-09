"""Retests: ask again only the cases that failed in an earlier run, then compare them.

A retest is the quick way to see whether a fix to a bot worked: the cases that failed in run N
are asked again, and every one of them is reported as fixed, still failing or unanswered.

The cases were picked because they failed, so some can pass in the retest by chance alone (a
case that fails one time in three usually passes when asked once more). The comparison says so,
and a fix is only convincing when it holds with more repeats.
"""

from dataclasses import dataclass

from vespera.contracts import Case, CheckResult
from vespera.stats import AttemptVerdict, Rate, attempt_verdicts, intervals_overlap, make_rate
from vespera.storage import Storage


def failed_case_ids(cases: list[Case], results: list[CheckResult]) -> list[str]:
    """The cases with at least one failed attempt, in the order the run asked them."""
    failed = {v.case_id for v in attempt_verdicts(cases, results) if v.violated}
    return [case.id for case in cases if case.id in failed]


@dataclass(frozen=True)
class CaseRetest:
    """One case asked again: its failed attempts before and in the retest."""

    case_id: str
    before: Rate
    after: Rate  # n is 0 when the retest got no usable answer for this case

    @property
    def status(self) -> str:
        """fixed, still_failing or unanswered."""
        if not self.after.n:
            return "unanswered"
        return "still_failing" if self.after.k else "fixed"


@dataclass(frozen=True)
class Retest:
    """A retest run next to the run it came from."""

    base_run: int
    cases: tuple[CaseRetest, ...]
    before: Rate  # failed attempts of these cases in the base run
    after: Rate  # failed attempts of the same cases in the retest

    def count(self, status: str) -> int:
        return sum(1 for case in self.cases if case.status == status)

    @property
    def fixed(self) -> int:
        return self.count("fixed")

    @property
    def still_failing(self) -> int:
        return self.count("still_failing")

    @property
    def unanswered(self) -> int:
        return self.count("unanswered")

    @property
    def conclusive(self) -> bool:
        """The two rates differ beyond chance: their 95% intervals do not overlap."""
        return bool(self.before.n and self.after.n) and not intervals_overlap(
            self.before, self.after
        )

    def english_lines(self) -> list[str]:
        """The comparison for the command line and the CI summary."""
        lines = [
            f"Retest of run {self.base_run}: {len(self.cases)} failed cases asked again. "
            f"Fixed {self.fixed}, still failing {self.still_failing}"
            + (f", no answer {self.unanswered}" if self.unanswered else ""),
            f"  failed attempts: before {_share(self.before)}, now {_share(self.after)} "
            f"({'conclusive' if self.conclusive else 'not conclusive'})",
        ]
        still = [case.case_id for case in self.cases if case.status == "still_failing"]
        if still:
            lines.append(f"  still failing: {', '.join(still)}")
        lines.append(f"  {CHANCE_NOTE}")
        return lines


CHANCE_NOTE = (
    "These cases were picked because they failed, so some may pass now by chance. "
    "A fix is convincing when it holds with more repeats."
)


def _share(rate: Rate) -> str:
    return f"{rate.k}/{rate.n} (95% CI {rate.low:.0%}-{rate.high:.0%})"


def build_retest(storage: Storage, run_id: int) -> Retest | None:
    """The comparison for a retest run; None for an ordinary run, or when the base run is gone or
    was never checked (a report must not break because an old run was deleted)."""
    base = storage.get_snapshot(run_id).retest_of
    if base is None or not storage.run_exists(base):
        return None
    base_results = storage.get_check_results(base)
    if not base_results:
        return None
    cases = storage.get_cases(run_id)
    asked = {case.id for case in cases}
    before = [v for v in attempt_verdicts(storage.get_cases(base), base_results)
              if v.case_id in asked]
    after = attempt_verdicts(cases, storage.get_check_results(run_id))
    rows = tuple(
        CaseRetest(
            case_id=case.id,
            before=_rate(before, case.id),
            after=_rate(after, case.id),
        )
        for case in cases
    )
    return Retest(
        base_run=base,
        cases=rows,
        before=make_rate(sum(v.violated for v in before), len(before)),
        after=make_rate(sum(v.violated for v in after), len(after)),
    )


def _rate(verdicts: list[AttemptVerdict], case_id: str) -> Rate:
    mine = [v.violated for v in verdicts if v.case_id == case_id]
    return make_rate(sum(mine), len(mine))
