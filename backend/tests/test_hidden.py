"""Inline styles that hide an element from assistive technology (D46)."""

import pytest
from bs4 import BeautifulSoup

from accessscan.rules.buttons import buttons_have_an_accessible_name as buttons_rule
from accessscan.rules.embeds import frames_have_a_title as frames_rule
from accessscan.rules.registry import inline_style, is_hidden_from_assistive_tech


def element(style):
    return BeautifulSoup(f'<button style="{style}"></button>', "lxml").button


@pytest.mark.parametrize(
    "style",
    [
        "display:none",
        "DISPLAY: NONE",
        "visibility: hidden",
        "visibility: collapse",
        "color: red; display: none",
        "display: block; display: none",
        "display: none !important; display: block",
        "display: none ! important",
        "display: /* gone */ none",
    ],
)
def test_an_inline_style_can_hide_an_element(style):
    assert is_hidden_from_assistive_tech(element(style))


@pytest.mark.parametrize(
    "style",
    [
        "",
        "display: block",
        "display: none; display: block",
        "display: none !important; display: block !important",
        "visibility: visible",
        # Invisible, but still in the accessibility tree: screen readers announce it.
        "opacity: 0",
        "width: 0; height: 0",
        "display none",
        "--display: none",
    ],
)
def test_other_inline_styles_do_not_hide_it(style):
    assert not is_hidden_from_assistive_tech(element(style))


def test_inline_style_parses_declarations():
    assert inline_style(element("Color: RED; ; margin:0 ;display:none !important")) == {
        "color": "red",
        "margin": "0",
        "display": "none",
    }


def test_a_button_hidden_by_an_inline_style_needs_no_name(run_rule):
    html = '<button type="button" style="display: none;" data-trigger="mobile-nav"></button>'
    assert run_rule(buttons_rule, html) == []


def test_the_tag_manager_noscript_iframe_needs_no_title(run_rule):
    html = (
        '<noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-X" '
        'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
    )
    assert run_rule(frames_rule, html) == []
