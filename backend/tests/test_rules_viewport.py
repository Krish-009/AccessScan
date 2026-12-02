"""Rule 10 — the viewport must not stop users zooming (WCAG 1.4.4)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.viewport import RULE_ID
from accessscan.rules.viewport import viewport_allows_zoom as viewport_rule


def page(*contents, name="viewport"):
    """A page whose <head> holds one viewport meta per content string, in order."""
    metas = "".join(f'<meta name="{name}" content="{content}">' for content in contents)
    return f"<html><head>{metas}</head></html>"


@pytest.mark.parametrize(
    "html",
    [
        page("width=device-width, initial-scale=1"),
        page("width=device-width, user-scalable=yes"),
        page("width=device-width, user-scalable=1"),
        page("width=device-width, user-scalable=device-width"),
        page("width=device-width, maximum-scale=2"),
        page("width=device-width, maximum-scale=5.0"),
        page("width=device-width, maximum-scale=device-width"),
        # A negative scale is ignored by browsers ("auto"), so it imposes no cap.
        page("width=device-width, maximum-scale=-1"),
        # minimum-scale and initial-scale do not limit zooming in.
        page("width=device-width, initial-scale=1, minimum-scale=1"),
        # Not a viewport meta.
        '<meta name="description" content="user-scalable=no">',
        # Only the last viewport meta takes effect; the earlier bad one never applies.
        page("user-scalable=no", "width=device-width, initial-scale=1"),
        '<meta charset="utf-8"><p>No viewport at all</p>',
        '<meta name="viewport">',
    ],
)
def test_passes(run_rule, html):
    assert run_rule(viewport_rule, html) == []


@pytest.mark.parametrize(
    ("html", "blocker"),
    [
        (page("width=device-width, initial-scale=1, user-scalable=no"), "user-scalable=no"),
        (page("width=device-width, user-scalable=0"), "user-scalable=0"),
        # Browsers treat any value they do not recognise as "no".
        (page("width=device-width, user-scalable=false"), "user-scalable=false"),
        (page("width=device-width, maximum-scale=1"), "maximum-scale=1"),
        (page("width=device-width, maximum-scale=1.5"), "maximum-scale=1.5"),
        (page("width=device-width, maximum-scale=yes"), "maximum-scale=yes"),
        (page("width=device-width, maximum-scale=no"), "maximum-scale=no"),
        # Case-insensitive name, keys and values; spaces around "=".
        (page("Width=Device-Width, User-Scalable = NO", name="Viewport"), "user-scalable=no"),
        # Semicolons and whitespace are also accepted as separators.
        (page("width=device-width; user-scalable=no"), "user-scalable=no"),
        (page("width=device-width user-scalable=no"), "user-scalable=no"),
        # The last value for a repeated key wins.
        (page("user-scalable=yes, user-scalable=no"), "user-scalable=no"),
        # Only the last viewport meta takes effect, and that one is bad.
        (page("width=device-width", "maximum-scale=1"), "maximum-scale=1"),
    ],
)
def test_fails(run_rule, html, blocker):
    issues = run_rule(viewport_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "1.4.4"
    assert blocker in issues[0].message
    assert issues[0].fix


def test_both_blockers_are_one_issue_naming_both(run_rule):
    [issue] = run_rule(viewport_rule, page("width=device-width, maximum-scale=1, user-scalable=no"))
    assert "user-scalable=no" in issue.message
    assert "maximum-scale=1" in issue.message
    assert issue.snippet.startswith("<meta")
