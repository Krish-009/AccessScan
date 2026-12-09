"""`<template>` handling in the scanner's parse (D46): inert templates are dropped and
declarative shadow roots are rendered, slots filled, as a browser does."""

import pytest
from bs4 import TemplateString

from accessscan.scanner import parse, scan


def page(body):
    return (
        '<!doctype html><html lang="en"><head><title>Test page</title></head>'
        f"<body><h1>Test page</h1>{body}</body></html>"
    )


def rule_ids(body):
    return [issue.rule_id for issue in scan(page(body))]


@pytest.mark.parametrize(
    "body",
    [
        # Inert: never rendered, so never scanned.
        '<template><img src="a.png"><a href="/x"></a><button></button></template>',
        '<template shadowrootmode="sideways"><img src="a.png"></template>',
        # <ul> cannot host a shadow root, so the template stays inert.
        '<ul><template shadowrootmode="open"><li><img src="a.png"></li></template></ul>',
    ],
)
def test_inert_template_content_is_not_scanned(body):
    assert rule_ids(body) == []


@pytest.mark.parametrize("mode", ["open", "closed", "OPEN"])
def test_a_declarative_shadow_root_is_scanned(mode):
    body = f'<x-card><template shadowrootmode="{mode}"><img src="a.png"></template></x-card>'
    assert rule_ids(body) == ["image-alt"]


@pytest.mark.parametrize(
    "body",
    [
        # The pattern on MDN: names inside server-rendered (Lit) shadow roots.
        '<nav-menu><template shadowrootmode="open"><a href="/de/"><!--lit-part-->Deutsch'
        "<!--/lit-part--></a><button><!--lit-part-->Light<!--/lit-part--></button>"
        "</template></nav-menu>",
        '<x-switch><template shadowrootmode="open"><label><input type="checkbox">'
        "Remember my language</label></template></x-switch>",
        '<x-link><template shadowrootmode="open"><a href="/x" aria-labelledby="l">'
        '<span id="l">Discussions</span></a></template></x-link>',
        # A built-in element can host one too.
        '<div><template shadowrootmode="open"><button>Close</button></template></div>',
    ],
)
def test_text_inside_a_shadow_root_names_its_controls(body):
    assert rule_ids(body) == []


@pytest.mark.parametrize(
    "body",
    [
        '<x-button><template shadowrootmode="open"><button><slot></slot></button>'
        "</template>Save</x-button>",
        '<x-link><template shadowrootmode="open"><a href="/"><slot name="label"></slot></a>'
        '</template><span slot="label">Home page</span></x-link>',
        # Nothing assigned: the slot's own content is the fallback.
        '<x-button><template shadowrootmode="open"><button><slot>Close</slot></button>'
        "</template></x-button>",
    ],
)
def test_slots_are_filled_from_the_hosts_children(body):
    assert rule_ids(body) == []


def test_an_empty_slot_leaves_the_control_unnamed():
    body = (
        '<x-button><template shadowrootmode="open"><button><slot name="label"></slot>'
        "</button></template><span>Not slotted</span></x-button>"
    )
    assert rule_ids(body) == ["button-name"]


def test_host_children_assigned_to_no_slot_are_not_rendered():
    body = (
        '<x-card><template shadowrootmode="open"><p>Card</p></template><img src="a.png"></x-card>'
    )
    assert rule_ids(body) == []


def test_only_the_first_slot_with_a_name_receives_the_children():
    tree = parse(
        '<x-a><template shadowrootmode="open"><p id="one"><slot></slot></p>'
        '<p id="two"><slot>Fallback</slot></p></template>Text</x-a>'
    )
    assert tree.find(id="one").get_text() == "Text"
    assert tree.find(id="two").get_text() == "Fallback"


def test_only_a_hosts_first_declarative_template_attaches():
    body = (
        '<x-a><template shadowrootmode="open"><img src="a.png" alt="A"></template>'
        '<template shadowrootmode="open"><img src="b.png"></template></x-a>'
    )
    assert rule_ids(body) == []


def test_nested_shadow_roots_pass_slotted_content_through():
    body = (
        '<outer-el><template shadowrootmode="open">'
        '<inner-el><template shadowrootmode="open"><button><slot></slot></button></template>'
        "<slot></slot></inner-el>"
        "</template>Go</outer-el>"
    )
    tree = parse(page(body))
    assert tree.find("button").get_text() == "Go"
    assert rule_ids(body) == []


def test_no_template_or_template_text_survives_the_parse():
    tree = parse(
        page(
            "<template><p>inert</p></template>"
            '<x-a><template shadowrootmode="open"><p>shadow</p><slot></slot></template>'
            "light</x-a>"
        )
    )
    assert tree.find("template") is None
    assert tree.find("slot") is None
    assert not [s for s in tree.descendants if isinstance(s, TemplateString)]
    assert tree.find("x-a").get_text() == "shadowlight"
