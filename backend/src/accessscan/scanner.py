"""Runs every registered rule against one parsed page."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from accessscan.models import Issue
from accessscan.rules import REGISTRY

PARSER = "lxml"

# `</body>` and `</html>`, any case, with or without stray attributes, but not the end tag of
# a custom element such as `</body-copy>` (hence the lookahead rather than `\b`).
DOCUMENT_END_TAGS = re.compile(r"</(?:body|html)(?=[\s/>])[^>]*>", re.IGNORECASE)


def scan(html: str) -> list[Issue]:
    """Check `html` against every registered rule.

    The page is parsed once and the same tree is handed to all rules: parsing dominates the
    cost of a scan, so re-parsing per rule would multiply it by the rule count.

    Issues come back in rule-registration order, and in document order within a rule.
    Grouping by severity is the report's job, not the scanner's.

    `</body>` and `</html>` are removed first. lxml stops at `</html>` and drops everything
    after it, but browsers parse that content into `<body>` and render it, and tag managers
    do put images and iframes there. Without the end tags lxml keeps going to the end of
    the input, which gives the tree a browser builds (D29).
    """
    soup = BeautifulSoup(DOCUMENT_END_TAGS.sub("", html), PARSER)
    return [issue for rule_fn in REGISTRY for issue in rule_fn(soup)]
