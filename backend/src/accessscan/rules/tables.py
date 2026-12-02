"""Rule 12 — data tables mark their header cells (WCAG 1.3.1)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    is_decorative,
    is_hidden_from_assistive_tech,
    rule,
    snippet_of,
)

RULE_ID = "table-headers"
WCAG = "1.3.1"
FIX = (
    'Mark the header cells with <th> (and scope="col" or scope="row") so screen readers '
    "can announce which column and row each value belongs to. If the table is only for "
    'layout, add role="presentation" instead.'
)

HEADER_ROLES = frozenset({"columnheader", "rowheader"})


def _is_header(cell: Tag) -> bool:
    return cell.name == "th" or (cell.get("role") or "").strip().lower() in HEADER_ROLES


@rule
def data_tables_have_headers(soup: BeautifulSoup) -> Iterator[Issue]:
    for table in soup.find_all("table"):
        if is_hidden_from_assistive_tech(table) or is_decorative(table):
            continue
        # Without a layout engine we cannot run axe-core's full data-table heuristic, so
        # only its two cheapest layout signals are used (D26): a table that holds another
        # table is page scaffolding, and a single cell has nothing for a header to label.
        if table.find("table") is not None:
            continue
        # No nested table, so every cell found here belongs to this table.
        cells = table.find_all(["td", "th"])
        if len(cells) < 2 or any(_is_header(cell) for cell in cells):
            continue

        yield Issue(
            rule_id=RULE_ID,
            wcag=WCAG,
            severity=Severity.MODERATE,
            message="Table has no header cells, so screen readers cannot say which column "
            "or row a value belongs to.",
            snippet=snippet_of(table),
            fix=FIX,
        )
