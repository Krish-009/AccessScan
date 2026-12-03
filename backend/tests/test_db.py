"""Schema, migration and connection set-up (db.py, migrations/)."""

import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, StatementError

from accessscan.db import (
    DATABASE_URL_ENV,
    Base,
    IssueRow,
    ScanRow,
    SiteRow,
    database_url,
    make_engine,
    normalise_url,
)

APP_TABLES = {"sites", "scans", "issues"}


def _scan(site_id, **overrides):
    fields = {
        "id": uuid.uuid4(),
        "site_id": site_id,
        "url": "https://example.com/",
        "score": 90,
        "duration_ms": 5,
        "created_at": datetime(2026, 12, 2, 9, 30, tzinfo=UTC),
    }
    return ScanRow(**(fields | overrides))


def _issue(**overrides):
    fields = {
        "position": 0,
        "rule_id": "image-alt",
        "severity": "critical",
        "message": "m",
        "snippet": "<img>",
        "fix": "f",
    }
    return IssueRow(**(fields | overrides))


@pytest.fixture
def site_id(db_session):
    site = SiteRow(host="example.com")
    db_session.add(site)
    db_session.commit()
    return site.id


# --- The migration -------------------------------------------------------------------------


def test_the_migration_builds_exactly_the_schema_the_models_describe(db_engine):
    # db_engine's schema came from `alembic upgrade head` (conftest), never from
    # create_all, so any drift between the migration and db.py shows up here.
    with db_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_the_migration_downgrades_to_nothing_and_upgrades_again(tmp_path, alembic_config):
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    config = alembic_config(url=url)

    def tables():
        engine = make_engine(url)
        try:
            return set(inspect(engine).get_table_names())
        finally:
            engine.dispose()  # release the file so Windows can delete tmp_path

    command.upgrade(config, "head")
    assert tables() == APP_TABLES | {"alembic_version"}
    command.downgrade(config, "base")
    assert tables() == {"alembic_version"}
    command.upgrade(config, "head")
    assert tables() == APP_TABLES | {"alembic_version"}


# --- Constraints the database enforces on its own ------------------------------------------


def test_an_issue_must_belong_to_a_saved_scan(db_session):
    # Also proves SQLite enforces foreign keys, which it does only with the PRAGMA.
    db_session.add(_issue(scan_id=uuid.uuid4()))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_severity_must_be_one_of_the_four_levels(db_session, site_id):
    db_session.add(_scan(site_id, issues=[_issue(severity="urgent")]))
    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("score", [-1, 101])
def test_a_score_must_be_between_0_and_100(db_session, site_id, score):
    db_session.add(_scan(site_id, score=score))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_each_host_has_only_one_site_row(db_session, site_id):
    db_session.add(SiteRow(host="example.com"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_two_issues_in_one_scan_cannot_share_a_position(db_session, site_id):
    db_session.add(_scan(site_id, issues=[_issue(position=0), _issue(position=0)]))
    with pytest.raises(IntegrityError):
        db_session.commit()


# --- Timestamps ----------------------------------------------------------------------------


def test_timestamps_come_back_in_utc_whatever_zone_they_were_saved_in(
    db_sessions, db_session, site_id
):
    saved = datetime(2026, 12, 2, 12, 0, 0, 123456, tzinfo=timezone(timedelta(hours=2)))
    scan = _scan(site_id, created_at=saved)
    db_session.add(scan)
    db_session.commit()

    with db_sessions() as fresh:
        loaded = fresh.get(ScanRow, scan.id).created_at
    assert loaded == saved  # the same instant, to the microsecond...
    assert loaded.tzinfo is UTC  # ...expressed in UTC


def test_a_naive_timestamp_is_refused(db_session, site_id):
    db_session.add(_scan(site_id, created_at=datetime(2026, 12, 2, 12, 0)))
    with pytest.raises(StatementError, match="timezone-aware"):
        db_session.commit()


# --- Configuration -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@db:5432/scan", "postgresql+psycopg://u:p@db:5432/scan"),
        ("postgresql://u:p@db/scan", "postgresql+psycopg://u:p@db/scan"),
        ("postgresql+psycopg://u:p@db/scan", "postgresql+psycopg://u:p@db/scan"),
        ("sqlite:///local.db", "sqlite:///local.db"),
    ],
)
def test_plain_postgres_urls_get_the_installed_driver(given, expected):
    assert normalise_url(given) == expected


@pytest.mark.parametrize("value", [None, "", "   "])
def test_there_is_no_default_database(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    else:
        monkeypatch.setenv(DATABASE_URL_ENV, value)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        database_url()


def test_the_database_url_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv(DATABASE_URL_ENV, "postgres://u:p@db/scan")
    assert database_url() == "postgresql+psycopg://u:p@db/scan"
