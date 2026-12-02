"""Rules 7 and 8 — heading order (WCAG 1.3.1) and a single h1 (best practice)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.headings import H1_RULE_ID, ORDER_RULE_ID
from accessscan.rules.headings import headings_do_not_skip_levels as order_rule
from accessscan.rules.headings import page_has_one_h1 as h1_rule

# --- Rule 7: skipped heading levels ------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        "<h1>A</h1><h2>B</h2><h2>C</h2>",
        "<h1>A</h1><h2>B</h2><h3>C</h3><h4>D</h4><h5>E</h5><h6>F</h6>",
        # Climbing back out by any amount closes sections; it is not a skip.
        "<h1>A</h1><h2>B</h2><h3>C</h3><h4>D</h4><h2>E</h2><h3>F</h3>",
        "<h1>A</h1><h2>B</h2><h3>C</h3><h1>D</h1>",
        # The first heading has nothing to skip from (D22); a missing h1 is rule 8's job.
        "<h2>A</h2><h3>B</h3>",
        "<h3>Sidebar</h3>",
        # A heading hidden from assistive tech is not in the outline, so it causes no jump.
        '<h1>A</h1><h4 aria-hidden="true">Hidden</h4><h2>B</h2>',
        "<h1>A</h1><h4 hidden>Hidden</h4><h2>B</h2>",
        '<h1>A</h1><h4 role="presentation">Styled text</h4><h2>B</h2>',
        "<p>No headings</p>",
        "",
    ],
)
def test_order_passes(run_rule, html):
    assert run_rule(order_rule, html) == []


@pytest.mark.parametrize(
    ("html", "jump"),
    [
        ("<h1>A</h1><h3>B</h3>", "from h1 to h3, skipping h2,"),
        ("<h2>A</h2><h4>B</h4>", "from h2 to h4, skipping h3,"),
        ("<h1>A</h1><h6>B</h6>", "from h1 to h6, skipping h2, h3, h4, h5,"),
        ("<H1>A</H1><H3>B</H3>", "from h1 to h3, skipping h2,"),
        # Headings are compared across the whole document, not within one container.
        ("<header><h1>A</h1></header><main><h3>B</h3></main>", "from h1 to h3"),
        # A hidden h2 does not bridge the gap: the outline a user hears goes h1 -> h3.
        ('<h1>A</h1><h2 aria-hidden="true">B</h2><h3>C</h3>', "from h1 to h3"),
    ],
)
def test_order_fails(run_rule, html, jump):
    issues = run_rule(order_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == ORDER_RULE_ID
    assert issues[0].severity == Severity.MODERATE
    assert issues[0].wcag == "1.3.1"
    assert jump in issues[0].message
    assert issues[0].fix


def test_order_reports_each_skip_at_the_heading_that_made_it(run_rule):
    html = "<h1>A</h1><h3>B</h3><h4>C</h4><h6>D</h6>"
    issues = run_rule(order_rule, html)
    assert [issue.snippet for issue in issues] == ["<h3>B</h3>", "<h6>D</h6>"]
    # Each jump is measured from the heading just before it, so h3 -> h4 is fine even
    # though h3 itself was a skip.
    assert "from h4 to h6" in issues[1].message


# --- Rule 8: zero or multiple h1 ---------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><h1>Opening hours</h1><h2>Weekdays</h2></body></html>",
        "<h1>Only one</h1>",
        # The extra h1s are not in the outline, so the page has exactly one.
        '<h1>Main</h1><h1 aria-hidden="true">Clone</h1><h1 hidden>Other</h1>',
        '<h1>Main</h1><h1 role="none">Styled text</h1>',
        # An empty document is not a page.
        "",
    ],
)
def test_h1_passes(run_rule, html):
    assert run_rule(h1_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><h2>A</h2><h3>B</h3></body></html>",
        "<p>No headings at all</p>",
        "<h1>A</h1><h1>B</h1>",
        "<h1>A</h1><section><h1>B</h1></section><article><h1>C</h1></article>",
        # The only h1 is hidden, so a screen reader user finds none.
        '<h1 aria-hidden="true">Logo text</h1><h2>A</h2>',
    ],
)
def test_h1_fails(run_rule, html):
    issues = run_rule(h1_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == H1_RULE_ID
    assert issues[0].severity == Severity.MINOR
    # A best practice, not a WCAG failure: no criterion, so no WCAG link either.
    assert issues[0].wcag is None
    assert issues[0].wcag_url is None
    assert issues[0].fix


def test_h1_messages_and_snippets(run_rule):
    [none] = run_rule(h1_rule, '<html><body class="home"><h2>A</h2></body></html>')
    [many] = run_rule(h1_rule, "<h1>A</h1><h1>B</h1><h1>C</h1>")
    assert "no <h1>" in none.message
    assert none.snippet == '<body class="home">'
    # One finding for the page, naming the count, pointing at the first surplus h1.
    assert "3 <h1> headings" in many.message
    assert many.snippet == "<h1>B</h1>"
