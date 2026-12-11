"""Rule registry and the helpers every rule shares.

A rule is a function that takes the parsed page and yields `Issue`s. Registration is by
decorator so adding a rule is a one-line change and no central list can fall out of sync
with the modules that exist.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from html import escape

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.dammit import EntitySubstitution
from bs4.formatter import HTMLFormatter

from accessscan.models import Issue
from accessscan.privacy import HIDDEN, public_attribute, public_markup

RuleFn = Callable[[BeautifulSoup], Iterator[Issue]]

REGISTRY: list[RuleFn] = []

_WHITESPACE = re.compile(r"\s+")
_EDGE_PUNCTUATION = re.compile(r"^[^\w]+|[^\w]+$")
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_IMPORTANT = re.compile(r"!\s*important\s*$")


def rule(fn: RuleFn) -> RuleFn:
    """Register a rule. Scan order follows registration order."""
    REGISTRY.append(fn)
    return fn


def normalise(text: str | None) -> str:
    """Collapse whitespace the way a screen reader would when announcing a name."""
    if not text:
        return ""
    return _WHITESPACE.sub(" ", text.replace("\xa0", " ")).strip()


def is_hidden_from_assistive_tech(element: Tag) -> bool:
    """True if the element is explicitly removed from the accessibility tree.

    Such elements are not announced at all, so naming rules do not apply to them and
    flagging one would be a false positive. That covers `aria-hidden="true"`, `hidden`,
    and an inline style of `display: none` or `visibility: hidden` (D46). Stylesheets
    cannot be seen without a browser, so CSS from anywhere else is not.
    """
    if element.get("aria-hidden") == "true" or element.has_attr("hidden"):
        return True
    style = inline_style(element)
    return style.get("display") == "none" or style.get("visibility") in {"hidden", "collapse"}


def inline_style(element: Tag) -> dict[str, str]:
    """The element's `style` attribute as property -> value, lower-cased.

    As in the cascade, a later declaration of a property wins over an earlier one, unless
    only the earlier one is `!important`.
    """
    declarations: dict[str, tuple[str, bool]] = {}
    for declaration in _CSS_COMMENT.sub("", element.get("style") or "").split(";"):
        name, colon, raw = declaration.partition(":")
        name = name.strip().lower()
        if not colon or not name:
            continue
        value = raw.strip().lower()
        important = bool(_IMPORTANT.search(value))
        if important:
            value = _IMPORTANT.sub("", value).strip()
        if name in declarations and declarations[name][1] and not important:
            continue
        declarations[name] = (value, important)
    return {name: value for name, (value, _important) in declarations.items()}


def is_decorative(element: Tag) -> bool:
    """True if the element is explicitly marked as presentational."""
    return (element.get("role") or "").strip().lower() in {"presentation", "none"}


def labelledby_text(element: Tag, soup: BeautifulSoup) -> str:
    """Text of the elements `aria-labelledby` points at.

    A reference to an id that is not on the page yields no name, which is the whole point
    of resolving it rather than treating the attribute's presence as sufficient.
    """
    names = []
    for target_id in (element.get("aria-labelledby") or "").split():
        target = soup.find(id=target_id)
        if target is not None:
            names.append(normalise(target.get_text()))
    return normalise(" ".join(name for name in names if name))


def accessible_name(element: Tag, soup: BeautifulSoup) -> str:
    """Approximate the accessible name of an interactive element.

    Not a full implementation of the ARIA accessible-name computation — that needs CSS and
    a layout engine. The rules only ask whether a name exists, so the order below is for
    producing a readable name in the report, not for spec-accurate precedence.
    """
    referenced = labelledby_text(element, soup)
    if referenced:
        return referenced

    aria_label = normalise(element.get("aria-label"))
    if aria_label:
        return aria_label

    if element.name in {"input", "button"}:
        value = normalise(element.get("value"))
        if value:
            return value

    text = normalise(element.get_text())
    if text:
        return text

    for image in element.find_all("img"):
        alt = normalise(image.get("alt"))
        if alt:
            return alt

    return normalise(element.get("title"))


def strip_edge_punctuation(text: str) -> str:
    """ "Click here!" -> "click here", so decoration does not hide a vague label."""
    return _EDGE_PUNCTUATION.sub("", text.lower())


class _PublicFormatter(HTMLFormatter):
    """Writes HTML as `str(element)` does, without what a public report must not show (D55)."""

    def attributes(self, tag: Tag) -> list[tuple[str, object]]:
        return [(name, public_attribute(name, value)) for name, value in super().attributes(tag)]

    def substitute(self, ns: str) -> str:
        # The text in a <textarea> is what its `value` would be, if it had one.
        in_a_tag = isinstance(ns, NavigableString) and ns.parent is not None
        if in_a_tag and ns.parent.name == "textarea" and ns.strip():
            return HIDDEN
        return super().substitute(ns)


_PUBLIC = _PublicFormatter(entity_substitution=EntitySubstitution.substitute_xml)


def snippet_of(element: Tag) -> str:
    """The offending markup, as a public report may show it. `Issue` cuts it to 200 characters."""
    return public_markup(element.decode(formatter=_PUBLIC))


def opening_tag_of(element: Tag) -> str:
    """`<html lang="">` alone, for issues about a page-level element.

    `snippet_of` would serialise the element's whole subtree — for `<html>` or `<body>`,
    the entire page — only for `Issue` to throw all but 200 characters away.
    """
    attributes = []
    for name, value in element.attrs.items():
        shown = public_attribute(name, value)
        text = " ".join(shown) if isinstance(shown, list) else shown
        attributes.append(f' {name}="{escape(text, quote=True)}"')
    return public_markup(f"<{element.name}{''.join(attributes)}>")


def page_root(soup: BeautifulSoup) -> Tag | None:
    """The `<html>` element, or None for an empty document.

    The parser synthesises `<html>` for any non-blank input, even a bare fragment, so this
    is None only when there was no markup at all. Page-level rules judge nothing then:
    there is no page to have a language, a title, or a heading.
    """
    return soup.find("html")
