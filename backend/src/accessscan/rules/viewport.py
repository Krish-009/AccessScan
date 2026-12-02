"""Rule 10 — the viewport must not stop users zooming (WCAG 1.4.4)."""

from __future__ import annotations

import re
from collections.abc import Iterator

from bs4 import BeautifulSoup

from accessscan.models import Issue, Severity
from accessscan.rules.registry import rule, snippet_of

RULE_ID = "meta-viewport"
WCAG = "1.4.4"
FIX = (
    "Remove user-scalable=no and any maximum-scale below 2 from the viewport meta tag. "
    'content="width=device-width, initial-scale=1" is enough. People with low vision zoom '
    "to read, and these settings block pinch-zoom on mobile."
)

MINIMUM_MAXIMUM_SCALE = 2.0

# Pairs are separated by commas, semicolons or whitespace, with optional space around "=".
_PAIR = re.compile(r"([^\s,;=]+)\s*=\s*([^\s,;=]*)")
_NUMERIC_PREFIX = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")
_DEVICE_KEYWORDS = frozenset({"device-width", "device-height"})


def _properties(content: str) -> dict[str, str]:
    """`"width=device-width, User-Scalable = NO"` -> {"width": ..., "user-scalable": "no"}.

    A key given twice keeps its last value, as browsers do.
    """
    return {key.lower(): value.lower() for key, value in _PAIR.findall(content)}


def _number(value: str) -> float | None:
    """Leading number of a value ("1.0" -> 1.0, "2abc" -> 2.0), the way browsers read it."""
    match = _NUMERIC_PREFIX.match(value)
    return float(match.group()) if match else None


def _user_scalable_blocks_zoom(value: str) -> bool:
    """Browser semantics (Blink and WebKit share them).

    "yes", "device-width", "device-height" and numbers of magnitude 1 or more allow zoom.
    "no", numbers between -1 and 1, and *any unrecognised value* block it — so the common
    `user-scalable=false` blocks zoom just as `no` does.
    """
    if value == "yes" or value in _DEVICE_KEYWORDS:
        return False
    number = _number(value)
    return number is None or abs(number) < 1


def _maximum_scale(value: str) -> float | None:
    """The scale a browser takes from `maximum-scale`, or None if it ignores the value.

    "yes" means 1.0 and the device keywords mean 10.0. A negative number means "auto" (no
    cap), and "no" or any unrecognised value means 0.
    """
    if value == "yes":
        return 1.0
    if value in _DEVICE_KEYWORDS:
        return 10.0
    number = _number(value)
    if number is None:
        return 0.0
    return None if number < 0 else number


@rule
def viewport_allows_zoom(soup: BeautifulSoup) -> Iterator[Issue]:
    viewports = [
        meta
        for meta in soup.find_all("meta")
        if (meta.get("name") or "").lower() == "viewport" and meta.has_attr("content")
    ]
    if not viewports:
        return
    # Each viewport meta replaces the previous one outright, so only the last takes
    # effect. Judging the others would flag settings the browser never applies.
    meta = viewports[-1]
    properties = _properties(meta["content"])

    blockers = []
    if "user-scalable" in properties and _user_scalable_blocks_zoom(properties["user-scalable"]):
        blockers.append(f"user-scalable={properties['user-scalable']}")
    if "maximum-scale" in properties:
        scale = _maximum_scale(properties["maximum-scale"])
        if scale is not None and scale < MINIMUM_MAXIMUM_SCALE:
            blockers.append(f"maximum-scale={properties['maximum-scale']}")
    if not blockers:
        return

    yield Issue(
        rule_id=RULE_ID,
        wcag=WCAG,
        severity=Severity.SERIOUS,
        message=f"The viewport stops users zooming ({', '.join(blockers)}), so text cannot "
        "be enlarged to 200%.",
        snippet=snippet_of(meta),
        fix=FIX,
    )
