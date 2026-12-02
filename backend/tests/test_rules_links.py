"""Rule 2 — link purpose must be clear from the link text (WCAG 2.4.4)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.links import (
    RULE_ID_EMPTY,
    RULE_ID_VAGUE,
    VAGUE_NAMES,
)
from accessscan.rules.links import (
    links_describe_their_destination as links_rule,
)


@pytest.mark.parametrize(
    "html",
    [
        '<a href="/report">Read the 2026 annual report</a>',
        '<a href="/"><img src="/logo.png" alt="Return to the home page"></a>',
        '<a href="/report" aria-label="Read the 2026 annual report">more</a>',
        '<a href="/report" aria-labelledby="t">more</a><span id="t">Annual report</span>',
        '<a href="/report" title="Read the 2026 annual report"></a>',
        '<a href="/report"><span>Annual</span> <span>report</span></a>',
        # No href, so there is no link to name.
        "<a>Just an anchor</a>",
        '<a href="/x" aria-hidden="true"></a>',
        # Whole-name comparison: a vague phrase inside a descriptive label is fine.
        '<a href="/report">Click here to read the 2026 annual report</a>',
        '<a href="/report">More about our accessibility work</a>',
    ],
)
def test_passes(run_rule, html):
    assert run_rule(links_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        '<a href="/x"></a>',
        '<a href="/x">   </a>',
        '<a href="/x">&nbsp;</a>',
        # An image with a deliberately empty alt contributes no name to its link.
        '<a href="/x"><img src="/icon.png" alt=""></a>',
        '<a href="/x"><span></span></a>',
        '<a href="/x" aria-labelledby="not-on-this-page"></a>',
    ],
)
def test_an_unnamed_link_is_critical(run_rule, html):
    issues = run_rule(links_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID_EMPTY
    assert issues[0].severity == Severity.CRITICAL
    assert issues[0].wcag == "2.4.4"


@pytest.mark.parametrize("phrase", sorted(VAGUE_NAMES))
def test_every_vague_phrase_is_moderate(run_rule, phrase):
    issues = run_rule(links_rule, f'<a href="/x">{phrase}</a>')
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID_VAGUE
    assert issues[0].severity == Severity.MODERATE
    assert phrase in issues[0].message


@pytest.mark.parametrize(
    "text",
    ["Click here!", "CLICK HERE", "  click here  ", "click here.", "→ Read more →"],
)
def test_decoration_and_case_do_not_hide_a_vague_label(run_rule, text):
    issues = run_rule(links_rule, f'<a href="/x">{text}</a>')
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID_VAGUE


def test_an_unnamed_link_is_not_also_reported_as_vague(run_rule):
    issues = run_rule(links_rule, '<a href="/x"></a>')
    assert [issue.rule_id for issue in issues] == [RULE_ID_EMPTY]
