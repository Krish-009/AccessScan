"""Rules 7 and 8 — headings form an outline (WCAG 1.3.1) with exactly one h1 (best practice)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    is_decorative,
    is_hidden_from_assistive_tech,
    opening_tag_of,
    page_root,
    rule,
    snippet_of,
)

ORDER_RULE_ID = "heading-order"
ORDER_WCAG = "1.3.1"
ORDER_FIX = (
    "Use heading levels in sequence: a section under an <h2> is an <h3>, not an <h4>. "
    "Screen reader users navigate by heading level, and a gap suggests missing content. "
    "If you want a smaller heading, change its size with CSS rather than its level."
)

H1_RULE_ID = "page-h1"
H1_FIX = (
    "Give the page exactly one <h1> that describes its main content, and use <h2>-<h6> "
    "for the sections beneath it."
)

HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")


def _outline(soup: BeautifulSoup) -> list[tuple[int, Tag]]:
    """Headings a screen reader would list, with their levels, in document order.

    A heading removed from the accessibility tree, or stripped of its semantics by
    role="presentation", is not in the outline a user navigates, so it can neither cause
    a skip nor count as the page's h1.
    """
    return [
        (int(element.name[1]), element)
        for element in soup.find_all(HEADING_TAGS)
        if not is_hidden_from_assistive_tech(element) and not is_decorative(element)
    ]


@rule
def headings_do_not_skip_levels(soup: BeautifulSoup) -> Iterator[Issue]:
    previous = None
    for level, element in _outline(soup):
        # Only going deeper by more than one is a skip. Climbing back out (h4 -> h2) closes
        # sections, and the first heading has nothing to skip from: a page that opens on
        # an h2 is missing its h1, which is rule 8's finding, not a skip (D22).
        if previous is not None and level > previous + 1:
            skipped = ", ".join(f"h{n}" for n in range(previous + 1, level))
            yield Issue(
                rule_id=ORDER_RULE_ID,
                wcag=ORDER_WCAG,
                severity=Severity.MODERATE,
                message=f"Heading level jumps from h{previous} to h{level}, skipping "
                f"{skipped}, which breaks the page outline.",
                snippet=snippet_of(element),
                fix=ORDER_FIX,
            )
        previous = level


@rule
def page_has_one_h1(soup: BeautifulSoup) -> Iterator[Issue]:
    root = page_root(soup)
    if root is None:
        return

    h1s = [element for level, element in _outline(soup) if level == 1]
    if not h1s:
        yield Issue(
            rule_id=H1_RULE_ID,
            wcag=None,
            severity=Severity.MINOR,
            message="The page has no <h1>, so there is no top-level heading to jump to.",
            snippet=opening_tag_of(soup.body or root),
            fix=H1_FIX,
        )
    elif len(h1s) > 1:
        # One finding per page, not per extra h1: the problem is the outline as a whole,
        # and five h1s should not weigh five times as much in the score (D23).
        yield Issue(
            rule_id=H1_RULE_ID,
            wcag=None,
            severity=Severity.MINOR,
            message=f"The page has {len(h1s)} <h1> headings, so it is unclear which one "
            "names the page.",
            snippet=snippet_of(h1s[1]),
            fix=H1_FIX,
        )
