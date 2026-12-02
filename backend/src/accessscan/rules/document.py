"""Rules 5 and 6 — the page declares its language (WCAG 3.1.1) and has a title (2.4.2)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from accessscan.models import Issue, Severity
from accessscan.rules.registry import normalise, opening_tag_of, page_root, rule, snippet_of

LANG_RULE_ID = "html-lang"
LANG_WCAG = "3.1.1"
LANG_FIX = (
    "Add a lang attribute to the <html> element naming the page's main language, such as "
    '<html lang="en">. Screen readers use it to pick the right voice and pronunciation.'
)

TITLE_RULE_ID = "document-title"
TITLE_WCAG = "2.4.2"
TITLE_FIX = (
    "Add a <title> inside <head> that says what this page is, such as "
    '"Opening hours - City Library". It is the first thing a screen reader announces and '
    "the name shown on the browser tab."
)


@rule
def page_declares_its_language(soup: BeautifulSoup) -> Iterator[Issue]:
    root = page_root(soup)
    if root is None:
        return
    # Only `lang` counts. In a text/html document `xml:lang` has no effect on the language
    # a browser reports, and only text/html is scanned (D13).
    if normalise(root.get("lang")):
        return

    if root.has_attr("lang"):
        message = "The <html> element's lang attribute is empty, so the page has no language."
    else:
        message = "The <html> element has no lang attribute, so the page has no language."
    yield Issue(
        rule_id=LANG_RULE_ID,
        wcag=LANG_WCAG,
        severity=Severity.SERIOUS,
        message=message + " Screen readers may read it in the wrong voice.",
        snippet=opening_tag_of(root),
        fix=LANG_FIX,
    )


def _document_title(soup: BeautifulSoup) -> Tag | None:
    """The element a browser would use as the page title.

    That is the first `<title>` in the document wherever it sits, except one inside inline
    SVG: that names the graphic, not the page, and the parser gives it the same tag name.
    A later non-empty `<title>` does not rescue an empty first one; browsers ignore it.
    """
    for title in soup.find_all("title"):
        if title.find_parent("svg") is None:
            return title
    return None


@rule
def page_has_a_title(soup: BeautifulSoup) -> Iterator[Issue]:
    root = page_root(soup)
    if root is None:
        return

    title = _document_title(soup)
    if title is None:
        yield Issue(
            rule_id=TITLE_RULE_ID,
            wcag=TITLE_WCAG,
            severity=Severity.SERIOUS,
            message="The page has no <title>, so nothing identifies it in a tab or to a "
            "screen reader.",
            snippet=opening_tag_of(soup.head or root),
            fix=TITLE_FIX,
        )
    elif not normalise(title.get_text()):
        yield Issue(
            rule_id=TITLE_RULE_ID,
            wcag=TITLE_WCAG,
            severity=Severity.SERIOUS,
            message="The page's <title> is empty, so nothing identifies it in a tab or to a "
            "screen reader.",
            snippet=snippet_of(title),
            fix=TITLE_FIX,
        )
