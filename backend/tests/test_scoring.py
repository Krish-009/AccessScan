"""The 0–100 score (D28): bounds, ordering, dampening, and determinism."""

import math
import random

import pytest

from accessscan.models import Issue, Severity
from accessscan.scanner import scan
from accessscan.scoring import (
    MAX_SCORE,
    MIN_SCORE,
    SCORE_SCALE,
    WEIGHTS,
    compute_score,
    penalty,
)

CRITICAL, SERIOUS, MODERATE, MINOR = (
    Severity.CRITICAL,
    Severity.SERIOUS,
    Severity.MODERATE,
    Severity.MINOR,
)


def make(rule_id, severity, n=1):
    return [
        Issue(rule_id=rule_id, severity=severity, message="m", snippet="<x>", fix="f")
        for _ in range(n)
    ]


def test_the_model_is_the_one_the_owner_signed_off():
    assert WEIGHTS == {CRITICAL: 10, SERIOUS: 5, MODERATE: 2, MINOR: 1}
    assert SCORE_SCALE == 50
    assert (MIN_SCORE, MAX_SCORE) == (1, 100)


def test_a_page_with_no_issues_scores_100(fixture_html):
    assert compute_score([]) == 100
    assert compute_score(scan(fixture_html("clean_page.html"))) == 100


def test_the_broken_fixture_scores_exactly_12(fixture_html):
    issues = scan(fixture_html("broken_page.html"))
    assert penalty(issues) == pytest.approx(104.925, abs=1e-3)
    assert compute_score(issues) == 12


@pytest.mark.parametrize(
    ("issues", "expected"),
    [
        # The worked examples recorded in D28.
        (make("a", MINOR), 98),
        (make("a", CRITICAL), 82),
        (make("a", CRITICAL, 4), 55),
        (make("a", CRITICAL) + make("b", CRITICAL) + make("c", CRITICAL) + make("d", CRITICAL), 45),
        (make("a", CRITICAL, 100), 22),
        ([issue for n in range(13) for issue in make(f"r{n}", CRITICAL, 100)], 1),
    ],
)
def test_worked_examples(issues, expected):
    assert compute_score(issues) == expected


def test_repeats_of_one_rule_are_dampened_logarithmically():
    assert penalty(make("form-label", SERIOUS, 3)) == pytest.approx(5 * (1 + math.log2(3)))
    # Four copies of one problem cost less than four different problems...
    four_copies = compute_score(make("a", CRITICAL, 4))
    four_rules = compute_score([i for r in "abcd" for i in make(r, CRITICAL)])
    assert four_copies > four_rules
    # ...but more than one copy.
    assert four_copies < compute_score(make("a", CRITICAL))


def test_a_hundred_instances_of_one_rule_do_not_zero_the_score():
    assert compute_score(make("image-alt", CRITICAL, 100)) > MIN_SCORE
    assert compute_score(make("image-alt", CRITICAL, 10_000)) > MIN_SCORE


def test_the_score_never_falls_below_the_floor():
    worst = [issue for n in range(50) for issue in make(f"r{n}", CRITICAL, 1000)]
    assert compute_score(worst) == MIN_SCORE


@pytest.mark.parametrize(
    ("worse", "better"),
    [(CRITICAL, SERIOUS), (SERIOUS, MODERATE), (MODERATE, MINOR), (CRITICAL, MINOR)],
)
def test_a_more_severe_issue_costs_more(worse, better):
    assert compute_score(make("a", worse)) < compute_score(make("a", better))


def test_adding_an_issue_never_raises_the_score(fixture_html):
    """Grow a page one random issue at a time from the broken fixture and from nothing."""
    pool = [(rule_id, severity) for severity in Severity for rule_id in ("a", "b", "c", "d", "e")]
    rng = random.Random(2026)  # seeded: the walk is the same on every run
    for start in ([], scan(fixture_html("broken_page.html"))):
        issues = list(start)
        previous_penalty, previous_score = penalty(issues), compute_score(issues)
        for _ in range(300):
            issues += make(*rng.choice(pool))
            assert penalty(issues) > previous_penalty
            assert compute_score(issues) <= previous_score
            previous_penalty, previous_score = penalty(issues), compute_score(issues)


def test_the_score_is_deterministic_and_ignores_issue_order(fixture_html):
    issues = scan(fixture_html("broken_page.html"))
    shuffled = list(issues)
    random.Random(7).shuffle(shuffled)
    assert penalty(issues) == penalty(list(reversed(issues))) == penalty(shuffled)
    assert compute_score(issues) == compute_score(shuffled) == compute_score(issues)


def test_scoring_accepts_any_iterable_once():
    # A generator can only be consumed once; scoring must not iterate it twice.
    assert compute_score(issue for issue in make("a", CRITICAL)) == 82
