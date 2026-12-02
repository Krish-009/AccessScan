"""Rule 2 — link purpose must be clear from the link text (WCAG 2.4.4)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    accessible_name,
    is_hidden_from_assistive_tech,
    rule,
    snippet_of,
    strip_edge_punctuation,
)

RULE_ID_EMPTY = "link-name"
RULE_ID_VAGUE = "link-vague-text"
WCAG = "2.4.4"

VAGUE_NAMES = frozenset({"click here", "here", "read more", "more", "link"})

FIX_EMPTY = (
    "Give the link text, or an aria-label, that says where it goes. If it wraps an image, "
    "put the description in that image's alt attribute."
)
FIX_VAGUE = (
    "Replace the link text with wording that describes the destination, such as "
    '"Read the 2026 annual report". Screen reader users often browse a list of links with '
    "no surrounding sentence to give them context."
)


@rule
def links_describe_their_destination(soup: BeautifulSoup) -> Iterator[Issue]:
    # Only elements with href are links; a bare <a> has no link role to name.
    for element in soup.find_all("a", href=True):
        if is_hidden_from_assistive_tech(element):
            continue

        name = accessible_name(element, soup)
        if not name:
            yield Issue(
                rule_id=RULE_ID_EMPTY,
                wcag=WCAG,
                severity=Severity.CRITICAL,
                message="Link has no accessible name, so it is announced only as “link”.",
                snippet=snippet_of(element),
                fix=FIX_EMPTY,
            )
            continue

        # Compared whole, not as a substring: "Click here to read the report" is fine.
        if strip_edge_punctuation(name) in VAGUE_NAMES:
            yield Issue(
                rule_id=RULE_ID_VAGUE,
                wcag=WCAG,
                severity=Severity.MODERATE,
                message=f"Link text “{name}” does not say where the link goes.",
                snippet=snippet_of(element),
                fix=FIX_VAGUE,
            )
