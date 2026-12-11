"""Saving scan reports and reading them back.

The only code that converts between the API models (`models.py`) and the tables (`db.py`).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session, joinedload, selectinload

from accessscan.db import IssueRow, ScanRow, SiteRow
from accessscan.models import HistoryEntry, Issue, ScanReport, Severity, SiteHistory

# Both dialects have the same INSERT ... ON CONFLICT DO NOTHING construct.
_INSERT_FOR_DIALECT = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}


def save_report(session: Session, report: ScanReport) -> None:
    """Save `report` and its issues in one transaction."""
    session.add(
        ScanRow(
            id=uuid.UUID(report.id),
            site_id=_site_id(session, report.host),
            url=report.url,
            query_hidden=report.query_hidden,
            score=report.score,
            duration_ms=report.duration_ms,
            created_at=report.created_at,
            issues=[
                IssueRow(
                    position=position,
                    rule_id=issue.rule_id,
                    wcag=issue.wcag,
                    severity=issue.severity.value,
                    message=issue.message,
                    snippet=issue.snippet,
                    fix=issue.fix,
                )
                for position, issue in enumerate(report.issues)
            ],
        )
    )
    session.commit()


def load_report(session: Session, scan_id: uuid.UUID) -> ScanReport | None:
    """The saved report with this id, or None.

    Two queries: the scan joined to its site, then its issues in order.
    """
    row = session.get(
        ScanRow,
        scan_id,
        options=[joinedload(ScanRow.site), selectinload(ScanRow.issues)],
        # Always read from the database. A row this session just saved would otherwise
        # come from the identity map without its site loaded.
        populate_existing=True,
    )
    if row is None:
        return None
    return ScanReport(
        id=str(row.id),
        url=row.url,
        query_hidden=row.query_hidden,
        host=row.site.host,
        score=row.score,
        duration_ms=row.duration_ms,
        created_at=row.created_at,
        issues=[
            Issue(
                rule_id=issue.rule_id,
                wcag=issue.wcag,
                severity=Severity(issue.severity),
                message=issue.message,
                snippet=issue.snippet,
                fix=issue.fix,
            )
            for issue in row.issues
        ],
    )


def site_history(session: Session, host: str, limit: int) -> SiteHistory | None:
    """The newest `limit` scans of `host`, newest first, or None if it was never scanned.

    Only the columns a history entry needs are selected, so no issue rows are read.
    """
    site_id = session.scalar(select(SiteRow.id).where(SiteRow.host == host))
    if site_id is None:
        return None
    rows = session.execute(
        select(ScanRow.id, ScanRow.url, ScanRow.query_hidden, ScanRow.score, ScanRow.created_at)
        .where(ScanRow.site_id == site_id)
        .order_by(ScanRow.created_at.desc())
        .limit(limit)
    )
    return SiteHistory(
        host=host,
        scans=[
            HistoryEntry(
                id=str(row.id),
                url=row.url,
                query_hidden=row.query_hidden,
                score=row.score,
                created_at=row.created_at,
            )
            for row in rows
        ],
    )


def _site_id(session: Session, host: str) -> int:
    """Id of the row for `host`, creating it on the host's first scan.

    Two first scans of one host can race (a double-clicked button is enough). A plain
    INSERT would make the loser fail on the unique constraint. With ON CONFLICT DO NOTHING
    the loser inserts nothing and finds the winner's row in the second SELECT. The first
    SELECT keeps the usual case, a host seen before, to a single read.
    """
    find = select(SiteRow.id).where(SiteRow.host == host)
    site_id = session.scalar(find)
    if site_id is None:
        _insert_site_ignoring_conflict(session, host)
        site_id = session.scalars(find).one()
    return site_id


def _insert_site_ignoring_conflict(session: Session, host: str) -> None:
    dialect = session.get_bind().dialect.name
    try:
        insert = _INSERT_FOR_DIALECT[dialect]
    except KeyError:
        raise RuntimeError(f"Unsupported database dialect: {dialect}") from None
    session.execute(insert(SiteRow).values(host=host).on_conflict_do_nothing())
