"""Agreement with axe-core on the rules both tools implement (D45).

Each URL is fetched once, with AccessScan's own fetcher, and scanned. The HTML is saved,
and scripts/axe/run-axe.mjs runs axe-core on those same bytes in a headless browser,
loaded with JavaScript off. So a disagreement comes from rule logic or from visibility
(axe-core applies the page's CSS; AccessScan cannot), never from the two tools fetching
different pages.

Agreement is judged per page: for each shared rule, does each tool flag the page at all?
Instance counts are recorded but not matched one to one, because the tools identify
elements differently (CSS selectors against HTML snippets).

    cd scripts/axe && npm ci && cd ../..      # once, from backend/
    python scripts/compare_axe.py
"""

from __future__ import annotations

import argparse
import functools
import json
import shutil
import subprocess  # nosec B404
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from accessscan.fetcher import FetchError, FetchResult, fetch
from accessscan.models import Issue
from accessscan.scanner import scan
from accessscan.scoring import compute_score, penalty
from benchmark import DEFAULT_URLS, load_urls

RUNNER_DIR = Path(__file__).with_name("axe")
RUNNER = RUNNER_DIR / "run-axe.mjs"
DEFAULT_PAUSE = 1.0  # seconds between page fetches
RUNNER_SECONDS_PER_PAGE = 60  # generous: the runner's own per-page limit is 45 s

NO_H1_PREFIX = "The page has no <h1>"


class CompareError(Exception):
    """The comparison cannot run: nothing fetched, runner not installed, and so on."""


def _every(_issue: Issue) -> bool:
    return True


def _no_h1(issue: Issue) -> bool:
    """Rule 8's "no h1" finding. Its "several h1s" finding has no axe-core counterpart."""
    return issue.message.startswith(NO_H1_PREFIX)


@dataclass(frozen=True)
class Pair:
    """One AccessScan rule and the axe-core rules that check the same thing."""

    ours: str
    axe: tuple[str, ...]  # the page is flagged if any of these reports it
    label: str = ""
    # Count axe-core's "needs review" (incomplete) as flagged, not just violations.
    axe_incomplete: bool = False
    keep: Callable[[Issue], bool] = _every  # which of our findings the axe rules can match
    note: str = ""

    @property
    def name(self) -> str:
        return self.label or self.ours


PAIRS: tuple[Pair, ...] = (
    Pair("image-alt", ("image-alt", "input-image-alt")),
    Pair("link-name", ("link-name",), note="Empty names only; vague text is a separate rule."),
    Pair("form-label", ("label", "select-name")),
    Pair("button-name", ("button-name", "input-button-name")),
    Pair("html-lang", ("html-has-lang",)),
    Pair("document-title", ("document-title",)),
    Pair("heading-order", ("heading-order",)),
    Pair(
        "page-h1",
        ("page-has-heading-one",),
        label="page-h1 (no h1)",
        keep=_no_h1,
        note="Only the no-h1 finding; axe-core has no rule against several h1s.",
    ),
    Pair("frame-title", ("frame-title",)),
    Pair("meta-viewport", ("meta-viewport",)),
    Pair(
        "video-caption",
        ("video-caption",),
        axe_incomplete=True,
        note="axe-core reports a video with no captions track as needs review, never as "
        "a violation, because captions may be burned in.",
    ),
    Pair(
        "table-headers",
        ("td-has-header",),
        note="Approximate: axe-core's rule is experimental and checks only data tables of "
        "3Ãƒâ€”3 cells or more, cell by cell.",
    ),
)

# Our findings with no axe-core counterpart, reported apart from the agreement figures.
UNSHARED = {
    "link-vague-text": "Vague link text such as 'click here': axe-core has no such rule.",
}


@dataclass(frozen=True)
class PageCounts:
    url: str
    score: int
    penalty: float
    ours: dict[str, int]  # pair name -> our findings
    axe: dict[str, int]  # pair name -> axe-core nodes
    unshared: dict[str, int]  # our rule id -> findings, for rules with no counterpart
    axe_other: dict[str, int]  # axe-core rule id -> nodes, for violated rules not paired
    axe_impacts: dict[str, int] = field(default_factory=dict)  # violated rules by impact


@dataclass(frozen=True)
class Agreement:
    name: str
    pages: int
    both: int
    ours_only: int
    axe_only: int
    neither: int

    @property
    def flagged(self) -> int:
        return self.both + self.ours_only + self.axe_only

    @property
    def agreement(self) -> float | None:
        """Share of pages where both tools flag the rule or neither does."""
        return (self.both + self.neither) / self.pages if self.pages else None

    @property
    def positive_agreement(self) -> float | None:
        """Share of the pages either tool flags that both flag.

        Most pages pass most rules, so the plain agreement is inflated by pages neither
        tool has anything to say about. This one is not.
        """
        return self.both / self.flagged if self.flagged else None


def count_page(url: str, issues: Sequence[Issue], axe_page: dict) -> PageCounts:
    """Our findings and axe-core's, per shared rule, for one page."""
    violations = {result["id"]: result["nodes"] for result in axe_page["violations"]}
    incomplete = {result["id"]: result["nodes"] for result in axe_page["incomplete"]}
    ours, axe = {}, {}
    for pair in PAIRS:
        ours[pair.name] = sum(1 for i in issues if i.rule_id == pair.ours and pair.keep(i))
        nodes = sum(violations.get(rule_id, 0) for rule_id in pair.axe)
        if pair.axe_incomplete:
            nodes += sum(incomplete.get(rule_id, 0) for rule_id in pair.axe)
        axe[pair.name] = nodes
    paired = {rule_id for pair in PAIRS for rule_id in pair.axe}
    return PageCounts(
        url=url,
        score=compute_score(issues),
        penalty=round(penalty(issues), 3),
        ours=ours,
        axe=axe,
        unshared={rid: sum(1 for i in issues if i.rule_id == rid) for rid in UNSHARED},
        axe_other={rid: n for rid, n in violations.items() if rid not in paired},
        axe_impacts=dict(Counter(r["impact"] or "none" for r in axe_page["violations"])),
    )


def agreements(pages: Sequence[PageCounts]) -> list[Agreement]:
    """The 2Ãƒâ€”2 table of page-level verdicts for each shared rule."""
    rows = []
    for pair in PAIRS:
        verdicts = Counter((p.ours[pair.name] > 0, p.axe[pair.name] > 0) for p in pages)
        rows.append(
            Agreement(
                name=pair.name,
                pages=len(pages),
                both=verdicts[True, True],
                ours_only=verdicts[True, False],
                axe_only=verdicts[False, True],
                neither=verdicts[False, False],
            )
        )
    return rows


def pooled(rows: Sequence[Agreement]) -> Agreement:
    """Every rule Ãƒâ€” page verdict in one table."""
    return Agreement(
        name="all shared rules",
        pages=sum(r.pages for r in rows),
        both=sum(r.both for r in rows),
        ours_only=sum(r.ours_only for r in rows),
        axe_only=sum(r.axe_only for r in rows),
        neither=sum(r.neither for r in rows),
    )


def disagreements(pages: Sequence[PageCounts]) -> list[dict[str, object]]:
    return [
        {"url": p.url, "rule": pair.name, "ours": p.ours[pair.name], "axe": p.axe[pair.name]}
        for p in pages
        for pair in PAIRS
        if (p.ours[pair.name] > 0) != (p.axe[pair.name] > 0)
    ]


def markdown(rows: Sequence[Agreement]) -> str:
    """The per-rule table for docs/metrics.md, with the pooled row last."""
    lines = [
        "| Rule | axe-core rule(s) | Both flag | Only AccessScan | Only axe-core | Neither "
        "| Agreement | Where either flags |",
        "|---|---|---|---|---|---|---|---|",
    ]
    axe_ids = {pair.name: ", ".join(pair.axe) for pair in PAIRS}
    for row in [*rows, pooled(rows)]:
        lines.append(
            f"| {row.name} | {axe_ids.get(row.name, '')} | {row.both} | {row.ours_only} "
            f"| {row.axe_only} | {row.neither} | {_percent(row.agreement)} "
            f"| {_percent(row.positive_agreement)} |"
        )
    return "\n".join(lines)


def run_node_runner(
    manifest: Path, output: Path, *, node: str = "node", browser: str | None = None
) -> dict:
    """Run scripts/axe/run-axe.mjs on the saved pages and return its results."""
    node_path = shutil.which(node)
    if node_path is None:
        raise CompareError(f"{node!r} not found: install Node.js 22 or later.")
    if not (RUNNER_DIR / "node_modules" / "axe-core").is_dir():
        raise CompareError(f"axe-core is not installed: run `npm ci` in {RUNNER_DIR}.")
    pages = len(json.loads(manifest.read_text(encoding="utf-8")))
    command = [node_path, str(RUNNER), str(manifest), str(output)]
    if browser:
        command += ["--browser", browser]
    try:
        # Only our own Node script, a fixed argument list and no shell.
        completed = subprocess.run(  # nosec B603
            command, check=False, timeout=RUNNER_SECONDS_PER_PAGE * pages + 60
        )
    except subprocess.TimeoutExpired as exc:
        raise CompareError(f"run-axe.mjs took over {exc.timeout:.0f} s.") from exc
    if completed.returncode != 0:
        raise CompareError(f"run-axe.mjs exited with status {completed.returncode}.")
    return json.loads(output.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class _Scanned:
    page: FetchResult
    file: Path
    issues: list[Issue]


def main(
    argv: Sequence[str] | None = None,
    *,
    fetch_page: Callable[[str], FetchResult] = fetch,
    run_axe: Callable[[Path, Path], dict] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--urls", type=Path, default=DEFAULT_URLS, help="one URL per line")
    parser.add_argument("--out", type=Path, default=Path("bench-results"), help="results folder")
    parser.add_argument(
        "--pause", type=float, default=DEFAULT_PAUSE, help="seconds between fetches"
    )
    parser.add_argument("--node", default="node", help="Node.js executable")
    parser.add_argument("--browser", help="Edge or Chrome executable (default: auto-detect)")
    args = parser.parse_args(argv)
    if run_axe is None:
        run_axe = functools.partial(run_node_runner, node=args.node, browser=args.browser)

    started_at = datetime.now(UTC)
    work = args.out / f"axe-{started_at:%Y%m%dT%H%M%SZ}"
    try:
        urls = load_urls(args.urls)
        scanned, fetch_errors = _fetch_and_scan(urls, work / "pages", fetch_page, sleep, args.pause)
        manifest = work / "manifest.json"
        entries = [{"url": s.page.url, "file": str(s.file.resolve())} for s in scanned]
        manifest.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        axe_record = run_axe(manifest, work / "axe.json")
    except CompareError as exc:
        print(f"compare_axe: {exc}", file=sys.stderr)
        return 1

    pages, axe_errors = [], []
    for item, axe_page in zip(scanned, axe_record["pages"], strict=True):
        if axe_page["ok"]:
            pages.append(count_page(item.page.url, item.issues, axe_page))
        else:
            axe_errors.append({"url": item.page.url, "error": axe_page["error"]})
    rows = agreements(pages)
    other_rules = Counter(rule_id for p in pages for rule_id in p.axe_other)

    record = {
        "started_at": started_at.isoformat(),
        "axe_version": axe_record.get("axeVersion"),
        "browser": axe_record.get("browser"),
        "viewport": next((p.get("viewport") for p in axe_record["pages"] if p["ok"]), None),
        "urls": urls,
        "fetch_errors": fetch_errors,
        "axe_errors": axe_errors,
        "pairs": [
            {"rule": p.name, "axe": list(p.axe), "axe_incomplete": p.axe_incomplete, "note": p.note}
            for p in PAIRS
        ],
        "unshared": UNSHARED,
        "agreement": [
            {**asdict(r), "agreement": r.agreement, "positive_agreement": r.positive_agreement}
            for r in [*rows, pooled(rows)]
        ],
        "disagreements": disagreements(pages),
        "axe_rules_not_paired": dict(other_rules.most_common()),
        "pages": [asdict(p) for p in pages],
    }
    out = work / "comparison.json"
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")

    print(
        f"{len(pages)} pages compared ({len(fetch_errors)} not fetched, "
        f"{len(axe_errors)} failed in axe-core), axe-core {record['axe_version']}, "
        f"{record['browser']}"
    )
    print(markdown(rows))
    for item in record["disagreements"]:
        print(f"  differs: {item['rule']} on {item['url']}: ours {item['ours']}, axe {item['axe']}")
    print(f"results: {out}")
    return 0


def _fetch_and_scan(
    urls: Sequence[str],
    folder: Path,
    fetch_page: Callable[[str], FetchResult],
    sleep: Callable[[float], None],
    pause: float,
) -> tuple[list[_Scanned], list[dict[str, str]]]:
    folder.mkdir(parents=True, exist_ok=True)
    scanned, errors = [], []
    for index, url in enumerate(urls):
        if index:
            sleep(pause)
        try:
            page = fetch_page(url)
        except FetchError as exc:
            errors.append({"url": url, "error": str(exc)})
            print(f"not fetched: {url}: {exc}", file=sys.stderr)
            continue
        file = folder / f"{index:02}.html"
        # Bytes, not text mode: text mode would turn \n into \r\n on Windows, and the browser
        # must get exactly what was scanned.
        file.write_bytes(page.html.encode("utf-8", errors="replace"))
        scanned.append(_Scanned(page, file, scan(page.html)))
    if not scanned:
        raise CompareError("No page could be fetched.")
    return scanned, errors


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


if __name__ == "__main__":
    sys.exit(main())
