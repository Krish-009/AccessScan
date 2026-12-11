"""Runs every registered rule against one parsed page."""

from __future__ import annotations

import re
from collections.abc import Iterable

from bs4 import BeautifulSoup, NavigableString, Tag, TemplateString

from accessscan.models import Issue
from accessscan.privacy import hiding
from accessscan.rules import REGISTRY

PARSER = "lxml"

# `</body>` and `</html>`, any case, with or without stray attributes, but not the end tag of
# a custom element such as `</body-copy>` (hence the lookahead rather than `\b`).
DOCUMENT_END_TAGS = re.compile(r"</(?:body|html)(?=[\s/>])[^>]*>", re.IGNORECASE)

# Elements a declarative shadow root may be attached to, besides custom elements (HTML
# standard, "valid shadow host name").
SHADOW_HOSTS = frozenset(
    {"article", "aside", "blockquote", "body", "div", "footer", "header", "main", "nav", "p"}
    | {"section", "span", "h1", "h2", "h3", "h4", "h5", "h6"}
)
SHADOW_ROOT_MODES = frozenset({"open", "closed"})


def scan(html: str, secrets: Iterable[str] = ()) -> list[Issue]:
    """Check `html` against every registered rule, hiding `secrets` in the issues' snippets.

    The page is parsed once and the same tree is handed to all rules: parsing dominates the
    cost of a scan, so re-parsing per rule would multiply it by the rule count.

    Issues come back in rule-registration order, and in document order within a rule.
    Grouping by severity is the report's job, not the scanner's.
    """
    soup = parse(html)
    with hiding(secrets):
        return [issue for rule_fn in REGISTRY for issue in rule_fn(soup)]


def parse(html: str) -> BeautifulSoup:
    """Parse `html` into the tree a browser renders, as far as markup alone can tell.

    `</body>` and `</html>` are removed first. lxml stops at `</html>` and drops everything
    after it, but browsers parse that content into `<body>` and render it, and tag managers
    do put images and iframes there. Without the end tags lxml keeps going to the end of
    the input, which gives the tree a browser builds (D29).

    Then `<template>` elements are resolved (D46): see `render_templates`.
    """
    soup = BeautifulSoup(DOCUMENT_END_TAGS.sub("", html), PARSER)
    render_templates(soup)
    return soup


def render_templates(soup: BeautifulSoup) -> None:
    """Replace each `<template>` with what a browser renders for it, in place.

    A plain template is inert: its content is never rendered, so it is removed. A template
    with `shadowrootmode` is a declarative shadow root, which the browser attaches to its
    parent and renders; component libraries that render on the server use it. Its content
    takes the template's place, with the host's children moved into its `<slot>`s: the
    "flat tree" that the accessibility tree is built from.

    Without this, text inside templates is invisible to the rules. BeautifulSoup stores it
    as `TemplateString`, which `get_text()` skips, so every link and button in a shadow
    root looked unnamed.
    """
    # Innermost first, so a nested shadow root is in place before the one around it slots.
    for template in reversed(soup.find_all("template")):
        host = template.parent
        if _is_declarative_shadow_root(template, host):
            _attach_shadow_root(template, host)
        else:
            template.decompose()


def _is_declarative_shadow_root(template: Tag, host: Tag | None) -> bool:
    if (template.get("shadowrootmode") or "").strip().lower() not in SHADOW_ROOT_MODES:
        return False
    if host is None or not (host.name in SHADOW_HOSTS or "-" in host.name):
        return False
    # A host takes one shadow root: the first declarative template. Later ones stay inert.
    first = next(
        child
        for child in host.find_all("template", recursive=False)
        if (child.get("shadowrootmode") or "").strip().lower() in SHADOW_ROOT_MODES
    )
    return first is template


def _attach_shadow_root(template: Tag, host: Tag) -> None:
    light = [child for child in host.contents if child is not template]

    # Assign the host's children to slots by name; children with no slot attribute, and
    # text, go to the default slot. The first slot with a name takes them all.
    assigned: dict[str, list] = {}
    for node in light:
        name = (node.get("slot") or "") if isinstance(node, Tag) else ""
        assigned.setdefault(name, []).append(node)
    filled = set()
    # Slots of nested shadow roots are already gone (unwrapped below), so these are ours.
    for slot in template.find_all("slot"):
        name = slot.get("name") or ""
        nodes = assigned.get(name, []) if name not in filled else []
        filled.add(name)
        if nodes:  # otherwise the slot shows its own content as a fallback
            slot.clear(decompose=True)
            for node in nodes:
                slot.append(node.extract())
        slot.unwrap()  # a slot renders as its contents, like `display: contents`

    for node in light:  # assigned to no slot, so not rendered
        if node.parent is host:
            node.extract()

    for string in [s for s in template.descendants if type(s) is TemplateString]:
        string.replace_with(NavigableString(str(string)))
    template.unwrap()
