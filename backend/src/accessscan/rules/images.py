"""Rule 1 — images need a text alternative (WCAG 1.1.1)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    is_decorative,
    is_hidden_from_assistive_tech,
    labelledby_text,
    normalise,
    rule,
    snippet_of,
)

RULE_ID = "image-alt"
WCAG = "1.1.1"
FIX = (
    "Add an alt attribute describing what the image conveys. If the image is purely "
    'decorative, use alt="" so screen readers skip it.'
)
FIX_BUTTON = (
    'Give the image button an alt attribute that says what it does, such as alt="Search". '
    'Unlike an <img>, a button is never decorative, so alt="" is not enough.'
)


@rule
def images_have_a_text_alternative(soup: BeautifulSoup) -> Iterator[Issue]:
    for element in soup.find_all(["img", "input"]):
        if element.name == "input" and (element.get("type") or "").lower() != "image":
            continue
        if is_hidden_from_assistive_tech(element) or is_decorative(element):
            continue
        is_button = element.name == "input"
        if is_button:
            # An image input is a submit button, so "decorative" is meaningless: its alt is
            # its label and must say what it does. alt="" leaves a nameless button (D21).
            if normalise(element.get("alt")):
                continue
        # On an <img>, alt="" is a deliberate "this image carries no meaning" and is
        # correct markup, so only a missing attribute is a failure.
        elif element.has_attr("alt"):
            continue
        if normalise(element.get("aria-label")) or labelledby_text(element, soup):
            continue

        yield Issue(
            rule_id=RULE_ID,
            wcag=WCAG,
            severity=Severity.CRITICAL,
            message=(
                "Image button has no alt text, so screen readers announce it as a button "
                "without saying what it does."
                if is_button
                else "Image has no alt attribute, so its meaning is lost to screen readers."
            ),
            snippet=snippet_of(element),
            fix=FIX_BUTTON if is_button else FIX,
        )
