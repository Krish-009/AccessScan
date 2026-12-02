"""Rule 1 — images need a text alternative (WCAG 1.1.1)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.images import RULE_ID
from accessscan.rules.images import images_have_a_text_alternative as images_rule


@pytest.mark.parametrize(
    "html",
    [
        '<img src="/cat.png" alt="A tabby cat asleep on a windowsill">',
        # alt="" is correct markup for a decorative image, not a missing alt.
        '<img src="/divider.png" alt="">',
        '<img src="/divider.png" role="presentation">',
        '<img src="/divider.png" role="none">',
        '<img src="/divider.png" ROLE="PRESENTATION">',
        '<img src="/divider.png" aria-hidden="true">',
        '<img src="/cat.png" aria-label="A tabby cat">',
        '<img src="/cat.png" aria-labelledby="cap"><span id="cap">A tabby cat</span>',
        '<input type="image" src="/go.png" alt="Run the search">',
        # Not an image input, so this rule does not apply.
        '<input type="text" name="q">',
        "<p>No images at all</p>",
    ],
)
def test_passes(run_rule, html):
    assert run_rule(images_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        '<img src="/hero.png">',
        '<input type="image" src="/go.png">',
        '<INPUT TYPE="IMAGE" src="/go.png">',
        # A role that is not presentational does not excuse a missing alt.
        '<img src="/hero.png" role="button">',
        # The attribute is present but points at an id that is not on the page, so it
        # produces no name at all.
        '<img src="/hero.png" aria-labelledby="not-on-this-page">',
        '<img src="/hero.png" aria-label="   ">',
    ],
)
def test_fails(run_rule, html):
    issues = run_rule(images_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID
    assert issues[0].severity == Severity.CRITICAL
    assert issues[0].wcag == "1.1.1"
    assert issues[0].fix


def test_reports_every_offending_image(run_rule):
    html = '<img src="/a.png"><img src="/b.png" alt="ok"><img src="/c.png">'
    issues = run_rule(images_rule, html)
    assert len(issues) == 2
    assert "/a.png" in issues[0].snippet
    assert "/c.png" in issues[1].snippet


def test_empty_alt_on_an_image_input_is_currently_treated_as_a_pass(run_rule):
    """Documents a literal reading of the spec that is probably wrong.

    The spec says `alt=""` passes, without carving out image inputs. But an image input is
    a submit button, and "decorative" is meaningless for a control: this markup is an
    unlabelled button. Flagged for the owner rather than changed unilaterally.
    """
    assert run_rule(images_rule, '<input type="image" src="/go.png" alt="">') == []
