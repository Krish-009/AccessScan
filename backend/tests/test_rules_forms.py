"""Rule 3 — form controls need a label (WCAG 1.3.1, 4.1.2)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.forms import (
    RULE_ID,
    SKIPPED_INPUT_TYPES,
)
from accessscan.rules.forms import (
    form_controls_have_labels as forms_rule,
)


@pytest.mark.parametrize(
    "html",
    [
        '<label for="q">Search terms</label><input id="q">',
        "<label>Search terms <input></label>",
        '<input aria-label="Search terms">',
        '<input aria-labelledby="l"><span id="l">Search terms</span>',
        '<input title="Search terms">',
        '<select aria-label="Country"><option>UK</option></select>',
        '<label for="c">Country</label><select id="c"><option>UK</option></select>',
        '<textarea aria-label="Notes"></textarea>',
        '<label for="n">Notes</label><textarea id="n"></textarea>',
        # A label that follows the control still counts; order does not matter.
        '<input id="q"><label for="q">Search terms</label>',
        '<input aria-hidden="true">',
        "<p>No form controls</p>",
    ],
)
def test_passes(run_rule, html):
    assert run_rule(forms_rule, html) == []


@pytest.mark.parametrize("input_type", sorted(SKIPPED_INPUT_TYPES))
def test_skips_input_types_this_rule_does_not_own(run_rule, input_type):
    assert run_rule(forms_rule, f'<input type="{input_type}">') == []


@pytest.mark.parametrize(
    "html",
    [
        "<input>",
        '<input type="text">',
        '<input type="email">',
        '<input type="checkbox">',
        "<select><option>UK</option></select>",
        "<textarea></textarea>",
    ],
)
def test_an_unlabelled_control_is_serious(run_rule, html):
    issues = run_rule(forms_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "1.3.1"


def test_a_placeholder_is_not_a_label(run_rule):
    issues = run_rule(forms_rule, '<input type="email" placeholder="Your email">')
    assert len(issues) == 1
    assert "placeholder" in issues[0].fix.lower()


@pytest.mark.parametrize(
    "html",
    [
        # Present but empty, so it announces nothing.
        '<label for="q"></label><input id="q">',
        '<input aria-label="   ">',
        # The for attribute points at a different control.
        '<label for="other">Search terms</label><input id="q">',
        '<input aria-labelledby="not-on-this-page">',
    ],
)
def test_a_label_that_resolves_to_nothing_still_fails(run_rule, html):
    assert len(run_rule(forms_rule, html)) == 1


def test_reports_each_unlabelled_control_once(run_rule):
    html = '<input><input aria-label="ok"><textarea></textarea>'
    issues = run_rule(forms_rule, html)
    assert len(issues) == 2
    assert [issue.snippet.startswith("<input") for issue in issues] == [True, False]
