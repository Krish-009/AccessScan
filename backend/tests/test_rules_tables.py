"""Rule 12 — data tables mark their header cells (WCAG 1.3.1)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.tables import RULE_ID
from accessscan.rules.tables import data_tables_have_headers as table_rule


@pytest.mark.parametrize(
    "html",
    [
        "<table><thead><tr><th>Day</th><th>Hours</th></tr></thead>"
        "<tbody><tr><td>Mon</td><td>9-5</td></tr></tbody></table>",
        # Row headers count as much as column headers.
        "<table><tr><th scope='row'>Mon</th><td>9-5</td></tr></table>",
        "<TABLE><TR><TH>Day</TH><TD>Mon</TD></TR></TABLE>",
        # ARIA header roles are announced as headers too.
        '<table><tr><td role="columnheader">Day</td><td role="columnheader">Hours</td></tr>'
        "<tr><td>Mon</td><td>9-5</td></tr></table>",
        # Explicitly a layout table.
        '<table role="presentation"><tr><td>Left</td><td>Right</td></tr></table>',
        '<table role="none"><tr><td>Left</td><td>Right</td></tr></table>',
        '<table aria-hidden="true"><tr><td>a</td><td>b</td></tr></table>',
        # A single cell has nothing for a header to label.
        "<table><tr><td>Boxed notice</td></tr></table>",
        "<table></table>",
        # Layout table (it holds a table) around a data table that has headers.
        "<table><tr><td>Nav</td><td>"
        "<table><tr><th>Day</th></tr><tr><td>Mon</td></tr></table>"
        "</td></tr></table>",
        "<p>No tables</p>",
    ],
)
def test_passes(run_rule, html):
    assert run_rule(table_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        "<table><tr><td>Monday</td><td>09:00-17:00</td></tr></table>",
        "<table><tr><td>Day</td></tr><tr><td>Monday</td></tr></table>",
        # A caption names the table; it does not mark which cells are headers.
        "<table><caption>Hours</caption><tr><td>Mon</td><td>9-5</td></tr></table>",
        # Bold first-row text looks like a header but is not announced as one.
        "<table><tr><td><b>Day</b></td><td><b>Hours</b></td></tr>"
        "<tr><td>Mon</td><td>9-5</td></tr></table>",
        # scope on a <td> is obsolete and makes nothing a header.
        "<table><tr><td scope='col'>Day</td><td scope='col'>Hours</td></tr></table>",
    ],
)
def test_fails(run_rule, html):
    issues = run_rule(table_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID
    assert issues[0].severity == Severity.MODERATE
    assert issues[0].wcag == "1.3.1"
    assert issues[0].fix


def test_a_table_holding_another_table_is_layout_but_the_inner_one_is_judged(run_rule):
    html = (
        "<table><tr><td>Sidebar</td><td>"
        "<table><tr><td>Mon</td><td>9-5</td></tr></table>"
        "</td></tr></table>"
    )
    issues = run_rule(table_rule, html)
    assert len(issues) == 1
    assert issues[0].snippet.startswith("<table><tr><td>Mon</td>")
