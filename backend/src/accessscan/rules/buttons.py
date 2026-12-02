"""Rule 4 — buttons need an accessible name (WCAG 4.1.2)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    accessible_name,
    is_hidden_from_assistive_tech,
    rule,
    snippet_of,
)

RULE_ID = "button-name"
WCAG = "4.1.2"
FIX = (
    "Put text inside the <button>, or give it an aria-label. An icon-only button needs an "
    "aria-label even when the icon looks obvious, because the icon is not text."
)

BUTTON_INPUT_TYPES = frozenset({"submit", "button", "reset"})
# Browsers supply a default label for these two ("Submit", "Reset") when value is absent,
# so a nameless one is still announced. type="button" gets no such fallback.
SELF_LABELLING_INPUT_TYPES = frozenset({"submit", "reset"})


@rule
def buttons_have_an_accessible_name(soup: BeautifulSoup) -> Iterator[Issue]:
    for element in soup.find_all(["button", "input"]):
        input_type = (element.get("type") or "").lower()
        if element.name == "input":
            if input_type not in BUTTON_INPUT_TYPES:
                continue
            if input_type in SELF_LABELLING_INPUT_TYPES and not element.has_attr("value"):
                continue
        if is_hidden_from_assistive_tech(element):
            continue
        if accessible_name(element, soup):
            continue

        yield Issue(
            rule_id=RULE_ID,
            wcag=WCAG,
            severity=Severity.CRITICAL,
            message="Button has no accessible name, so its action is not announced.",
            snippet=snippet_of(element),
            fix=FIX,
        )
