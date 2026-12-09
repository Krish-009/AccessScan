"""The 0–100 accessibility score (D28).

rule_penalty = weight × (1 + log2(n))     n = instances of that rule on the page
P            = Σ rule_penalty
score        = max(1, round(100 × exp(−P / SCORE_SCALE)))
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable

from accessscan.models import Issue, Severity

WEIGHTS: dict[Severity, int] = {
    Severity.CRITICAL: 10,
    Severity.SERIOUS: 5,
    Severity.MODERATE: 2,
    Severity.MINOR: 1,
}

# How quickly the score falls as the penalty grows: P = SCORE_SCALE takes 100 to 37. A
# judgement call (D28), re-checked on 22 real pages in M13 and kept (D47).
SCORE_SCALE = 50

MAX_SCORE = 100
# exp() never reaches 0, but rounding would. A floor of 1 keeps the worst possible page
# from reading as "the scan failed".
MIN_SCORE = 1


def penalty(issues: Iterable[Issue]) -> float:
    """Severity-weighted penalty, with repeats of one rule dampened logarithmically.

    A broken component repeated across a template is one fix, so a hundred copies cost
    more than one copy (log2 grows) but far less than a hundred different problems.

    Grouping is by rule *and* severity, so the result cannot depend on issue order even if
    a rule ever reported mixed severities; `fsum` makes the float sum order-independent too.
    """
    instances = Counter((issue.rule_id, issue.severity) for issue in issues)
    return math.fsum(
        WEIGHTS[severity] * (1 + math.log2(n)) for (_rule_id, severity), n in instances.items()
    )


def compute_score(issues: Iterable[Issue]) -> int:
    """100 for a page with no issues, falling towards (but never below) 1."""
    raw = MAX_SCORE * math.exp(-penalty(issues) / SCORE_SCALE)
    return max(MIN_SCORE, round(raw))
