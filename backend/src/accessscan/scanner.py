"""Runs every registered rule against one parsed page."""

from __future__ import annotations

from bs4 import BeautifulSoup

from accessscan.models import Issue
from accessscan.rules import REGISTRY

PARSER = "lxml"


def scan(html: str) -> list[Issue]:
    """Check `html` against every registered rule.

    The page is parsed once and the same tree is handed to all rules: parsing dominates the
    cost of a scan, so re-parsing per rule would multiply it by the rule count.

    Issues come back in rule-registration order, and in document order within a rule.
    Grouping by severity is the report's job, not the scanner's.
    """
    soup = BeautifulSoup(html, PARSER)
    return [issue for rule_fn in REGISTRY for issue in rule_fn(soup)]
