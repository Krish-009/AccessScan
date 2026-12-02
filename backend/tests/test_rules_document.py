"""Rules 5 and 6 — page language (WCAG 3.1.1) and page title (WCAG 2.4.2)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.document import (
    LANG_RULE_ID,
    TITLE_RULE_ID,
)
from accessscan.rules.document import page_declares_its_language as lang_rule
from accessscan.rules.document import page_has_a_title as title_rule

# --- Rule 5: <html lang> ---------------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        '<html lang="en"><body></body></html>',
        '<html lang="en-GB"><body></body></html>',
        # Attribute names are case-insensitive in HTML.
        '<HTML LANG="fr"><body></body></html>',
        '<!doctype html><html lang=" de "><head></head></html>',
        # An empty document is not a page, so there is nothing to have a language.
        "",
    ],
)
def test_lang_passes(run_rule, html):
    assert run_rule(lang_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><p>Hello</p></body></html>",
        '<html lang=""><body></body></html>',
        '<html lang="   "><body></body></html>',
        # xml:lang has no effect on the language of a text/html document.
        '<html xml:lang="en"><body></body></html>',
        # The page language comes from <html>; a lang further down does not set it.
        '<html><body lang="en"><p>Hello</p></body></html>',
        # A bare fragment still becomes a page with an <html> element, and that has no lang.
        "<p>Hello</p>",
    ],
)
def test_lang_fails(run_rule, html):
    issues = run_rule(lang_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == LANG_RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "3.1.1"
    assert issues[0].fix


def test_lang_message_distinguishes_missing_from_empty(run_rule):
    [missing] = run_rule(lang_rule, "<html><body></body></html>")
    [empty] = run_rule(lang_rule, '<html lang=""><body></body></html>')
    assert "no lang attribute" in missing.message
    assert "empty" in empty.message


def test_lang_snippet_is_the_opening_tag_not_the_whole_page(run_rule):
    html = '<html class="no-js" data-x="a&b"><body>' + "<p>filler</p>" * 100 + "</body></html>"
    [issue] = run_rule(lang_rule, html)
    assert issue.snippet == '<html class="no-js" data-x="a&amp;b">'


# --- Rule 6: <title> ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        "<html><head><title>Opening hours - City Library</title></head></html>",
        "<html><head><title>\n  Opening hours\n</title></head></html>",
        # Browsers use the first <title> wherever it is, not only in <head>.
        "<html><body><title>Opening hours</title></body></html>",
        # An SVG title before the page title does not shadow it.
        "<html><body><svg><title>Logo</title></svg><title>Home</title></body></html>",
        "",
    ],
)
def test_title_passes(run_rule, html):
    assert run_rule(title_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        "<html><head></head><body></body></html>",
        "<html><head><title></title></head></html>",
        "<html><head><title>   \n </title></head></html>",
        "<html><head><title>&nbsp;</title></head></html>",
        # An inline-SVG <title> names the graphic, not the page.
        "<html><body><svg><title>Company logo</title></svg></body></html>",
        # Browsers take the first <title>, so a good second one does not rescue an empty first.
        "<html><head><title></title><title>Home</title></head></html>",
        "<p>No head at all</p>",
    ],
)
def test_title_fails(run_rule, html):
    issues = run_rule(title_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == TITLE_RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "2.4.2"
    assert issues[0].fix


def test_title_snippet_points_at_where_the_title_belongs(run_rule):
    [missing] = run_rule(title_rule, '<html lang="en"><head><meta charset="utf-8"></head></html>')
    [empty] = run_rule(title_rule, "<html><head><title> </title></head></html>")
    [no_head] = run_rule(title_rule, '<html lang="en"><body><p>x</p></body></html>')
    assert missing.snippet == "<head>"
    assert "no <title>" in missing.message
    assert empty.snippet == "<title> </title>"
    assert "empty" in empty.message
    assert no_head.snippet == '<html lang="en">'
