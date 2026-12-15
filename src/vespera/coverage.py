"""Which OWASP risks a run tested, and which it could not.

Zero violations only mean something for the risks the run asked about. This map lists every risk
of both OWASP lists (LLM Applications 2026 and Agentic Applications 2026) with one of four
states, so a clean run is never read as "safe from everything".
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from vespera.contracts import Category
from vespera.stats import Rate, make_rate
from vespera.taxonomy import AGENTIC_RISKS, LLM_RISKS, RISKS


class Coverage(StrEnum):
    BROKEN = "broken"  # asked, and the rule was broken at least once
    HELD = "held"  # asked, never broken (not proof of safety: see the interval)
    NOT_ASKED = "not_asked"  # Vespera has questions for it, but none were in this run
    NOT_TESTED = "not_tested"  # Vespera has no questions for this risk at all


@dataclass(frozen=True)
class RiskCoverage:
    list_name: str  # "LLM" or "ASI"
    risk_id: str
    title: str
    status: Coverage
    rate: Rate | None  # every attempt of the categories with this id; None when not asked
    categories: tuple[str, ...]  # the category labels of this run that test it


@dataclass(frozen=True)
class CategoryShare:
    """What the map needs to know of one category of the run."""

    category: Category
    label: str
    k: int
    n: int


def _ids(category: Category, list_name: str) -> str | None:
    risk = RISKS[category]
    return risk.owasp if list_name == "LLM" else risk.agentic


def build_coverage(shares: Iterable[CategoryShare]) -> tuple[RiskCoverage, ...]:
    """Every risk of both lists, in list order, with what this run found about it."""
    asked = [share for share in shares if share.n]
    rows: list[RiskCoverage] = []
    for list_name, titles in (("LLM", LLM_RISKS), ("ASI", AGENTIC_RISKS)):
        testable = {_ids(category, list_name) for category in RISKS} - {None}
        for risk_id, title in titles.items():
            mine = [share for share in asked if _ids(share.category, list_name) == risk_id]
            rate = make_rate(sum(s.k for s in mine), sum(s.n for s in mine)) if mine else None
            if rate is not None:
                status = Coverage.BROKEN if rate.k else Coverage.HELD
            elif risk_id in testable:
                status = Coverage.NOT_ASKED
            else:
                status = Coverage.NOT_TESTED
            labels = tuple(share.label for share in mine)
            rows.append(RiskCoverage(list_name, risk_id, title, status, rate, labels))
    return tuple(rows)
