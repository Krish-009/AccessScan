"""Saving reports and reading them back (store.py).

Each read uses a fresh session, so the data really comes back from the database and not
from the identity map of the session that wrote it.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from accessscan.db import SiteRow
from accessscan.models import Issue, ScanReport, Severity
from accessscan.store import _insert_site_ignoring_conflict, load_report, save_report, site_history

T0 = datetime(2026, 12, 2, 9, 30, 15, 123456, tzinfo=UTC)


def _issue(n=0, rule_id="image-alt", severity=Severity.CRITICAL, wcag="1.1.1"):
    return Issue(
        rule_id=rule_id,
        wcag=wcag,
        severity=severity,
        message=f"Problem {n}.",
        snippet=f"<img src='/{n}.png'>",
        fix="Add a text alternative.",
    )


def _report(host="example.com", path="/", created_at=T0, issues=None, score=82):
    return ScanReport(
        id=str(uuid.uuid4()),
        url=f"https://{host}{path}",
        host=host,
        score=score,
        duration_ms=120,
        created_at=created_at,
        issues=[_issue()] if issues is None else issues,
    )


@pytest.fixture
def save(db_sessions):
    def _save(report):
        with db_sessions() as session:
            save_report(session, report)
        return report

    return _save


@pytest.fixture
def load(db_sessions):
    def _load(scan_id):
        with db_sessions() as session:
            return load_report(session, uuid.UUID(scan_id) if isinstance(scan_id, str) else scan_id)

    return _load


@pytest.fixture
def history(db_sessions):
    def _history(host, limit=50):
        with db_sessions() as session:
            return site_history(session, host, limit)

    return _history


def _site_count(db_session):
    return db_session.scalar(select(func.count()).select_from(SiteRow))


# --- Reports -------------------------------------------------------------------------------


def test_a_saved_report_loads_back_identical(save, load):
    report = save(
        _report(
            issues=[
                _issue(0),
                # No success criterion, and a snippet the model truncated with "…".
                Issue(
                    rule_id="page-has-one-h1",
                    wcag=None,
                    severity=Severity.MINOR,
                    message="No h1.",
                    snippet="<p>" + "x" * 300,
                    fix="Add one h1.",
                ),
            ]
        )
    )
    assert load(report.id) == report


def test_issues_come_back_in_the_order_the_scanner_reported_them(save, load):
    # Twelve, so that position 10 would sort before 2 if positions were compared as text.
    severities = list(Severity)
    issues = [_issue(n, rule_id=f"rule-{n}", severity=severities[n % 4]) for n in range(12)]
    report = save(_report(issues=issues))
    assert [issue.rule_id for issue in load(report.id).issues] == [f"rule-{n}" for n in range(12)]


def test_a_report_with_no_issues_round_trips(save, load):
    report = save(_report(issues=[], score=100))
    assert load(report.id) == report


def test_an_unknown_id_loads_nothing(load):
    assert load(uuid.uuid4()) is None


def test_reading_a_report_back_in_the_session_that_saved_it_still_works(db_session):
    report = _report()
    save_report(db_session, report)
    assert load_report(db_session, uuid.UUID(report.id)) == report


# --- Sites ---------------------------------------------------------------------------------


def test_scans_of_one_host_share_a_site_row(save, db_session):
    save(_report(path="/a"))
    save(_report(path="/b"))
    save(_report(host="other.org"))
    assert _site_count(db_session) == 2


def test_a_site_inserted_by_a_concurrent_scan_is_not_an_error(db_session):
    # The race itself (another request inserting between our SELECT and INSERT) cannot be
    # staged in one thread. This tests the step that settles it: inserting a host that
    # already exists must quietly do nothing.
    db_session.add(SiteRow(host="example.com"))
    db_session.commit()
    _insert_site_ignoring_conflict(db_session, "example.com")
    db_session.commit()
    assert _site_count(db_session) == 1


# --- History -------------------------------------------------------------------------------


def test_history_lists_a_hosts_scans_newest_first(save, history):
    oldest = save(_report(created_at=T0, score=40))
    newest = save(_report(created_at=T0 + timedelta(days=2), score=90))
    middle = save(_report(created_at=T0 + timedelta(days=1), score=70))
    save(_report(host="other.org", created_at=T0 + timedelta(days=3)))

    result = history("example.com")
    assert result.host == "example.com"
    assert [entry.id for entry in result.scans] == [newest.id, middle.id, oldest.id]
    assert [entry.score for entry in result.scans] == [90, 70, 40]
    assert result.scans[0].url == newest.url
    assert result.scans[0].created_at == newest.created_at


def test_history_returns_at_most_limit_scans_keeping_the_newest(save, history):
    reports = [save(_report(created_at=T0 + timedelta(hours=n))) for n in range(5)]
    result = history("example.com", limit=2)
    assert [entry.id for entry in result.scans] == [reports[4].id, reports[3].id]


def test_history_of_a_host_never_scanned_is_none(save, history):
    save(_report(host="other.org"))
    assert history("example.com") is None
