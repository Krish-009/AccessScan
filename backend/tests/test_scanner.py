"""The rule engine: registration, single parse, and whole-page behaviour."""

import pytest

from accessscan.models import SNIPPET_MAX_CHARS, Severity
from accessscan.rules import REGISTRY
from accessscan.scanner import DOCUMENT_END_TAGS, scan

RULE_COUNT = 12


def test_every_rule_module_registers_itself():
    assert len(REGISTRY) == RULE_COUNT
    assert len(set(REGISTRY)) == len(REGISTRY)


def test_a_compliant_page_reports_nothing(fixture_html):
    assert scan(fixture_html("clean_page.html")) == []


def test_a_broken_page_reports_every_rule(fixture_html):
    issues = scan(fixture_html("broken_page.html"))
    found = {issue.rule_id for issue in issues}
    assert found == {
        "image-alt",
        "link-name",
        "link-vague-text",
        "form-label",
        "button-name",
        "html-lang",
        "document-title",
        "heading-order",
        "page-h1",
        "frame-title",
        "meta-viewport",
        "video-caption",
        "table-headers",
    }


def test_broken_page_issue_counts_are_exact(fixture_html):
    issues = scan(fixture_html("broken_page.html"))
    counts: dict[str, int] = {}
    for issue in issues:
        counts[issue.rule_id] = counts.get(issue.rule_id, 0) + 1
    assert counts == {
        "image-alt": 2,  # <img> with no alt, and <input type="image"> with no alt
        "link-name": 2,  # the empty link, and the one wrapping an alt="" image
        "link-vague-text": 1,  # "click here"
        "form-label": 3,  # email input, select, textarea
        "button-name": 2,  # empty <button>, and <input type="button">
        "html-lang": 1,  # <html> with no lang
        "document-title": 1,  # <title></title>
        "heading-order": 1,  # h2 -> h4
        "page-h1": 1,  # no h1 at all
        "frame-title": 1,  # <iframe> with no title
        "meta-viewport": 1,  # user-scalable=no
        "video-caption": 1,  # <video> with a <source> but no <track>
        "table-headers": 1,  # one row of <td>s
    }


def test_every_issue_is_reportable(fixture_html):
    """Whatever the rules find has to be renderable: no blank fields, no huge snippets."""
    for issue in scan(fixture_html("broken_page.html")):
        assert issue.message.strip()
        assert issue.fix.strip()
        assert issue.snippet.strip()
        assert len(issue.snippet) <= SNIPPET_MAX_CHARS
        assert issue.severity in set(Severity)
        assert issue.wcag is None or issue.wcag_url


def test_malformed_html_does_not_crash_the_scan():
    issues = scan("<html><body><img src='/a.png'><p>unclosed <div><a href='/x'>")
    # The page-level rules still see a page: no lang, no title, no h1.
    assert {issue.rule_id for issue in issues} == {
        "image-alt",
        "link-name",
        "html-lang",
        "document-title",
        "page-h1",
    }


def test_an_empty_document_reports_nothing():
    assert scan("") == []


def test_markup_after_the_closing_html_tag_is_scanned(fixture_html):
    """Browsers render what follows </html>, so the scan must see it too (D29)."""
    issues = scan(fixture_html("after_html_end.html"))
    assert sorted(issue.rule_id for issue in issues) == ["frame-title", "image-alt"]
    assert any("/pixel.gif" in issue.snippet for issue in issues)


COMPLIANT_HEAD = "<html lang='en'><head><title>t</title></head><body><h1>x</h1>"


@pytest.mark.parametrize(
    "ending",
    [
        "</body></html>",
        "</BODY></HTML>",
        "</body ></html >",
        "</html>",
        "</body>",
    ],
)
def test_every_spelling_of_the_end_tags_is_handled(ending):
    issues = scan(COMPLIANT_HEAD + ending + "<img src='/late.png'>")
    assert [issue.rule_id for issue in issues] == ["image-alt"]


@pytest.mark.parametrize("tag", ["</body-copy>", "</html-fragment>", "</bodyx>", "<body>"])
def test_only_the_real_document_end_tags_are_removed(tag):
    assert DOCUMENT_END_TAGS.search(tag) is None
