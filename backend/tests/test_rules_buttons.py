"""Rule 4 — buttons need an accessible name (WCAG 4.1.2)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.buttons import RULE_ID
from accessscan.rules.buttons import buttons_have_an_accessible_name as buttons_rule


@pytest.mark.parametrize(
    "html",
    [
        "<button>Save</button>",
        '<button aria-label="Close the dialog"></button>',
        '<button aria-labelledby="l"></button><span id="l">Close</span>',
        '<button title="Close the dialog"></button>',
        '<button><img src="/x.png" alt="Close the dialog"></button>',
        "<button><span>Save</span></button>",
        '<input type="submit" value="Search">',
        '<input type="button" value="Open">',
        '<input type="reset" value="Start again">',
        # Browsers label a value-less submit/reset themselves ("Submit", "Reset").
        '<input type="submit">',
        '<input type="reset">',
        # Not a button.
        '<input type="text">',
        '<input type="image" src="/go.png">',
        '<button aria-hidden="true"></button>',
        "<p>No buttons</p>",
    ],
)
def test_passes(run_rule, html):
    assert run_rule(buttons_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        "<button></button>",
        "<button>   </button>",
        "<button>&nbsp;</button>",
        "<button><span></span></button>",
        '<button><img src="/x.png" alt=""></button>',
        '<button aria-labelledby="not-on-this-page"></button>',
        # type="button" gets no browser-supplied label, unlike submit and reset.
        '<input type="button">',
        '<input type="submit" value="">',
        '<input type="button" value="   ">',
    ],
)
def test_an_unnamed_button_is_critical(run_rule, html):
    issues = run_rule(buttons_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == RULE_ID
    assert issues[0].severity == Severity.CRITICAL
    assert issues[0].wcag == "4.1.2"
    assert issues[0].fix


def test_an_icon_only_button_needs_a_label(run_rule):
    html = '<button><svg viewBox="0 0 10 10"></svg></button>'
    assert len(run_rule(buttons_rule, html)) == 1
