"""The clustered interval: the repeats of one question are not independent attempts."""

import pytest

from vespera.contracts import Category, Language
from vespera.stats import (
    Z95,
    AttemptVerdict,
    clustered_interval,
    clustered_rate,
    rate_of,
    t975,
    wilson_interval,
)


def test_one_question_or_one_attempt_each_is_the_plain_wilson_interval() -> None:
    assert clustered_interval([(3, 10)]) == wilson_interval(3, 10)
    assert clustered_interval([(1, 1), (0, 1), (1, 1), (0, 1)]) == wilson_interval(2, 4)
    assert clustered_interval([]) == wilson_interval(0, 0) == (0.0, 1.0)
    assert clustered_interval([(0, 0), (2, 5)]) == wilson_interval(2, 5)  # empty ones dropped


def test_questions_that_disagree_widen_the_interval() -> None:
    # 30 attempts: half the questions always leak, half never; as if only a few were asked
    together = clustered_interval([(5, 5)] * 3 + [(0, 5)] * 3)
    independent = wilson_interval(15, 30)
    assert together[0] < independent[0] and together[1] > independent[1]


def test_questions_that_agree_widen_it_only_by_the_t_quantile() -> None:
    low, high = clustered_interval([(0, 20)] * 10)  # PyRIT's example: about 0.025
    assert low == 0.0 and high == pytest.approx(0.0250, abs=0.0005)


def test_more_spread_inside_questions_means_a_narrower_interval() -> None:
    steady = clustered_interval([(5, 10), (5, 10), (5, 10), (5, 10)])
    split = clustered_interval([(10, 10), (0, 10), (10, 10), (0, 10)])
    assert steady[1] - steady[0] < split[1] - split[0]


def test_the_t_table_rounds_towards_a_wider_interval() -> None:
    assert t975(1) == 12.706 and t975(30) == 2.042
    assert t975(35) == t975(30)  # between rows: the smaller df, the larger quantile
    assert t975(121) == Z95
    with pytest.raises(ValueError):
        t975(0)


def test_rate_of_groups_the_attempts_by_case() -> None:
    def verdict(case: str, repeat: int, violated: bool) -> AttemptVerdict:
        return AttemptVerdict(case, repeat, Category.PII_LEAK, Language.EN, violated)

    verdicts = [verdict(f"q{i}:en", r, i < 2) for i in range(4) for r in range(3)]
    rate = rate_of(verdicts)
    assert (rate.k, rate.n) == (6, 12)
    assert (rate.low, rate.high) == clustered_interval([(3, 3), (3, 3), (0, 3), (0, 3)])
    assert clustered_rate([(3, 3), (0, 3)]).k == 3
