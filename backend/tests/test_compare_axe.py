"""scripts/compare_axe.py: the rule map, the counting, and a full run with fakes."""

import json
from pathlib import Path

import pytest

import compare_axe
from accessscan.fetcher import FetchError, FetchResult
from accessscan.rules import (
    buttons,
    document,
    embeds,
    forms,
    headings,
    images,
    links,
    tables,
    viewport,
)
from accessscan.scanner import scan

AXE_RULE_LIST = compare_axe.RUNNER_DIR / "node_modules" / "axe-core" / "locales" / "_template.json"


def page(body, head="<title>Test page</title>"):
    return f'<!doctype html><html lang="en"><head>{head}</head><body>{body}</body></html>'


def axe_page(violations=(), incomplete=()):
    def results(pairs):
        return [{"id": rule_id, "impact": "serious", "nodes": n} for rule_id, n in pairs]

    return {"ok": True, "violations": results(violations), "incomplete": results(incomplete)}


def test_every_one_of_our_rules_is_paired_or_listed_as_unshared():
    ours = {
        images.RULE_ID,
        links.RULE_ID_EMPTY,
        links.RULE_ID_VAGUE,
        forms.RULE_ID,
        buttons.RULE_ID,
        document.LANG_RULE_ID,
        document.TITLE_RULE_ID,
        headings.ORDER_RULE_ID,
        headings.H1_RULE_ID,
        embeds.FRAME_RULE_ID,
        embeds.CAPTION_RULE_ID,
        viewport.RULE_ID,
        tables.RULE_ID,
    }
    paired = {pair.ours for pair in compare_axe.PAIRS}
    assert paired | set(compare_axe.UNSHARED) == ours
    assert not paired & set(compare_axe.UNSHARED)
    assert len({pair.name for pair in compare_axe.PAIRS}) == len(compare_axe.PAIRS)


@pytest.mark.skipif(not AXE_RULE_LIST.exists(), reason="run `npm ci` in scripts/axe")
def test_every_paired_axe_rule_exists_in_the_pinned_axe_core():
    axe_rules = json.loads(AXE_RULE_LIST.read_text(encoding="utf-8"))["rules"]
    for pair in compare_axe.PAIRS:
        for rule_id in pair.axe:
            assert rule_id in axe_rules, rule_id


def test_the_no_h1_filter_matches_rule_8s_finding_and_not_its_several_h1s_finding():
    [no_h1] = [i for i in scan(page("<h2>Section</h2>")) if i.rule_id == headings.H1_RULE_ID]
    [two_h1s] = [i for i in scan(page("<h1>A</h1><h1>B</h1>")) if i.rule_id == headings.H1_RULE_ID]
    assert compare_axe._no_h1(no_h1)
    assert not compare_axe._no_h1(two_h1s)


def test_count_page_counts_both_tools_per_shared_rule():
    html = page(
        '<h1>Shop</h1><img src="a.png"><img src="b.png"><a href="/x"></a>'
        '<a href="/more">click here</a><video src="v.mp4"></video>'
    )
    axe = axe_page(
        violations=[("image-alt", 2), ("link-name", 1), ("region", 3)],
        incomplete=[("video-caption", 1), ("color-contrast", 4)],
    )

    counts = compare_axe.count_page("https://shop.example/", scan(html), axe)

    assert counts.ours["image-alt"] == 2 and counts.axe["image-alt"] == 2
    assert counts.ours["link-name"] == 1 and counts.axe["link-name"] == 1
    # axe-core only ever asks for review of a video without captions; that counts here.
    assert counts.ours["video-caption"] == 1 and counts.axe["video-caption"] == 1
    assert counts.ours["page-h1 (no h1)"] == 0 and counts.axe["page-h1 (no h1)"] == 0
    assert counts.unshared == {"link-vague-text": 1}
    # Violated axe-core rules we have no pair for are kept apart; "needs review" ones are not.
    assert counts.axe_other == {"region": 3}
    assert counts.axe_impacts == {"serious": 3}
    assert 0 < counts.score < 100


def test_needs_review_counts_only_where_the_pair_says_so():
    axe = axe_page(incomplete=[("image-alt", 5), ("label", 2)])
    counts = compare_axe.count_page("https://a.example/", scan(page("<h1>A</h1>")), axe)
    assert counts.axe["image-alt"] == 0
    assert counts.axe["form-label"] == 0


def test_a_pair_with_several_axe_rules_adds_their_nodes():
    axe = axe_page(violations=[("label", 2), ("select-name", 1)])
    counts = compare_axe.count_page("https://a.example/", [], axe)
    assert counts.axe["form-label"] == 3


def counts(ours, axe, name="image-alt"):
    zero = {pair.name: 0 for pair in compare_axe.PAIRS}
    return compare_axe.PageCounts(
        url="u",
        score=100,
        penalty=0.0,
        ours={**zero, name: ours},
        axe={**zero, name: axe},
        unshared={},
        axe_other={},
    )


def test_agreements_build_the_page_level_two_by_two():
    pages = [counts(3, 1), counts(1, 0), counts(0, 2), counts(0, 0), counts(0, 0)]
    rows = {row.name: row for row in compare_axe.agreements(pages)}

    row = rows["image-alt"]
    assert (row.both, row.ours_only, row.axe_only, row.neither) == (1, 1, 1, 2)
    assert row.agreement == pytest.approx(3 / 5)
    assert row.positive_agreement == pytest.approx(1 / 3)
    # A rule neither tool flags anywhere agrees everywhere, with nothing to agree on.
    assert rows["frame-title"].agreement == 1.0
    assert rows["frame-title"].positive_agreement is None


def test_pooled_sums_every_rule_and_page():
    rows = compare_axe.agreements([counts(1, 1), counts(0, 1)])
    total = compare_axe.pooled(rows)
    rule_count = len(compare_axe.PAIRS)
    assert total.pages == 2 * rule_count
    assert (total.both, total.axe_only) == (1, 1)
    assert total.neither == 2 * rule_count - 2


def test_disagreements_name_the_page_and_rule():
    assert compare_axe.disagreements([counts(0, 4), counts(2, 2)]) == [
        {"url": "u", "rule": "image-alt", "ours": 0, "axe": 4}
    ]


def test_markdown_has_a_row_per_pair_and_a_pooled_row():
    rows = compare_axe.agreements([counts(1, 1), counts(0, 0)])
    lines = compare_axe.markdown(rows).splitlines()

    assert len(lines) == 2 + len(compare_axe.PAIRS) + 1
    assert lines[2] == "| image-alt | image-alt, input-image-alt | 1 | 0 | 0 | 1 | 100% | 100% |"
    assert lines[-1].startswith("| all shared rules |  | 1 | 0 | 0 |")


def test_runner_refuses_to_start_without_axe_core_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(compare_axe, "RUNNER_DIR", tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text("[]", encoding="utf-8")
    with pytest.raises(compare_axe.CompareError, match="npm ci"):
        compare_axe.run_node_runner(manifest, tmp_path / "out.json")


PAGES = {
    "https://a.example/": page('<h1>A</h1><img src="x.png">'),
    "https://b.example/": page("<h2>No h1</h2>\n<pre>line one\nline two</pre>"),
    "https://c.example/": page("<h1>C</h1>"),
}


def fake_fetch(url):
    if url == "https://down.example/":
        raise FetchError("https://down.example/ returned HTTP 503.")
    return FetchResult(url=url, content_type="text/html", html=PAGES[url])


def fake_axe(results):
    """A stand-in for the Node runner that answers from `results`, keyed by URL."""

    def run(manifest, output):
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        run.saved = {e["url"]: Path(e["file"]).read_bytes() for e in entries}
        return {
            "axeVersion": "4.14.1",
            "browser": "Edg/158",
            "pages": [{"url": e["url"], **results[e["url"]]} for e in entries],
        }

    return run


def test_main_compares_fetched_pages_and_writes_the_results(tmp_path, capsys):
    urls = tmp_path / "urls.txt"
    urls.write_text("\n".join([*PAGES, "https://down.example/"]), encoding="utf-8")
    run_axe = fake_axe(
        {
            "https://a.example/": axe_page(violations=[("image-alt", 1), ("region", 2)]),
            "https://b.example/": axe_page(),  # axe-core misses the missing h1 here
            "https://c.example/": {"ok": False, "error": "took over 45 s"},
        }
    )
    pauses = []

    code = compare_axe.main(
        ["--urls", str(urls), "--out", str(tmp_path / "out")],
        fetch_page=fake_fetch,
        run_axe=run_axe,
        sleep=pauses.append,
    )

    assert code == 0
    # The browser gets exactly the bytes that were scanned, newlines included.
    assert run_axe.saved["https://b.example/"] == PAGES["https://b.example/"].encode("utf-8")
    assert pauses == [compare_axe.DEFAULT_PAUSE] * 3
    [written] = (tmp_path / "out").glob("axe-*/comparison.json")
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["axe_version"] == "4.14.1"
    assert record["fetch_errors"] == [
        {"url": "https://down.example/", "error": "https://down.example/ returned HTTP 503."}
    ]
    assert record["axe_errors"] == [{"url": "https://c.example/", "error": "took over 45 s"}]
    assert [p["url"] for p in record["pages"]] == ["https://a.example/", "https://b.example/"]
    assert record["disagreements"] == [
        {"url": "https://b.example/", "rule": "page-h1 (no h1)", "ours": 1, "axe": 0}
    ]
    assert record["axe_rules_not_paired"] == {"region": 1}
    image_alt = next(r for r in record["agreement"] if r["name"] == "image-alt")
    assert (image_alt["both"], image_alt["neither"], image_alt["agreement"]) == (1, 1, 1.0)
    printed = capsys.readouterr().out
    assert "2 pages compared (1 not fetched, 1 failed in axe-core)" in printed
    assert "differs: page-h1 (no h1) on https://b.example/" in printed


def test_main_fails_cleanly_when_no_page_can_be_fetched(tmp_path, capsys):
    urls = tmp_path / "urls.txt"
    urls.write_text("https://down.example/", encoding="utf-8")

    code = compare_axe.main(
        ["--urls", str(urls), "--out", str(tmp_path)],
        fetch_page=fake_fetch,
        run_axe=fake_axe({}),
        sleep=lambda _: None,
    )

    assert code == 1
    assert "No page could be fetched" in capsys.readouterr().err
