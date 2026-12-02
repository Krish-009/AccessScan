"""Rule 3 — form controls need a label (WCAG 1.3.1, 4.1.2)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    is_hidden_from_assistive_tech,
    labelledby_text,
    normalise,
    rule,
    snippet_of,
)

RULE_ID = "form-label"
WCAG = "1.3.1"
FIX = (
    "Add a <label for=\"...\"> pointing at the control's id, wrap the control in a <label>, "
    "or give it an aria-label. A placeholder is not a label: it disappears as soon as the "
    "user types and many screen readers never announce it."
)

# Rule 1 covers image inputs; rule 4 covers the button-like types; hidden inputs have no
# user-facing presence at all.
SKIPPED_INPUT_TYPES = frozenset({"hidden", "submit", "button", "image", "reset"})


@rule
def form_controls_have_labels(soup: BeautifulSoup) -> Iterator[Issue]:
    for element in soup.find_all(["input", "select", "textarea"]):
        # An input with no type attribute behaves as type="text".
        if element.name == "input" and (
            (element.get("type") or "text").lower() in SKIPPED_INPUT_TYPES
        ):
            continue
        if is_hidden_from_assistive_tech(element):
            continue
        if _label_text(element, soup):
            continue

        yield Issue(
            rule_id=RULE_ID,
            wcag=WCAG,
            severity=Severity.SERIOUS,
            message=(
                f"<{element.name}> has no label, so its purpose is not announced to "
                "screen reader users."
            ),
            snippet=snippet_of(element),
            fix=FIX,
        )


def _label_text(element: Tag, soup: BeautifulSoup) -> str:
    """Any of the five labelling mechanisms the spec accepts. Placeholder is not one."""
    referenced = labelledby_text(element, soup)
    if referenced:
        return referenced

    for attribute in ("aria-label", "title"):
        value = normalise(element.get(attribute))
        if value:
            return value

    element_id = element.get("id")
    if element_id:
        for label in soup.find_all("label", attrs={"for": element_id}):
            text = normalise(label.get_text())
            if text:
                return text

    wrapping = element.find_parent("label")
    if wrapping is not None:
        return normalise(wrapping.get_text())

    return ""
