"""Database schema and connections (D32–D34).

A site has many scans and a scan has many issues. The Alembic migration in
`backend/migrations` creates the schema, in production and in the tests alike, so these
classes describe the tables but never create them.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import (
    URL,
    Boolean,
    CheckConstraint,
    DateTime,
    Dialect,
    Engine,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    TypeDecorator,
    Uuid,
    create_engine,
    event,
    false,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from accessscan.models import Severity

DATABASE_URL_ENV = "DATABASE_URL"
# The longest DNS name is 253 characters. A little slack costs nothing.
HOST_MAX_CHARS = 255

# Fixed constraint names, so a later migration can drop or alter a constraint by name on any
# backend. Without them Postgres invents names and SQLite has none.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_SEVERITY_VALUES = ", ".join(f"'{severity.value}'" for severity in Severity)


class UTCDateTime(TypeDecorator[datetime]):
    """A timezone-aware timestamp that is always UTC on the way in and on the way out.

    Postgres returns `timestamptz` in the connection's time zone, and SQLite stores no zone
    at all. Without this type, one row could serialise differently on each backend.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            # A naive time is ambiguous: refuse it rather than guess which zone it meant.
            raise ValueError("Timestamps must be timezone-aware.")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:  # SQLite: stored as UTC wall-clock time by the bind above
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class SiteRow(Base):
    """One host. History is grouped by host, so a site is created on its first scan."""

    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host: Mapped[str] = mapped_column(String(HOST_MAX_CHARS), unique=True)


class ScanRow(Base):
    """One saved report. The random UUID is the shareable link, so ids cannot be guessed."""

    __tablename__ = "scans"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("duration_ms >= 0", name="duration_ms_non_negative"),
        # Serves the history query: one site's scans, newest first.
        Index("ix_scans_site_id_created_at", "site_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)  # final URL after redirects; no length limit
    # Whether the URL had a query string. The string itself is never saved (D55).
    query_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    score: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    # lazy="raise": every query must say what it loads, so no N+1 query can creep in.
    site: Mapped[SiteRow] = relationship(lazy="raise")
    issues: Mapped[list[IssueRow]] = relationship(
        order_by="IssueRow.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class IssueRow(Base):
    """One issue in a report. `position` keeps the order the scanner reported them in."""

    __tablename__ = "issues"
    __table_args__ = (CheckConstraint(f"severity IN ({_SEVERITY_VALUES})", name="severity"),)

    scan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scans.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(64))
    wcag: Mapped[str | None] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    snippet: Mapped[str] = mapped_column(Text)
    fix: Mapped[str] = mapped_column(Text)


def database_url() -> str:
    """The configured database URL. There is no default (D33)."""
    url = os.environ.get(DATABASE_URL_ENV, "").strip()
    if not url:
        raise RuntimeError(
            f"{DATABASE_URL_ENV} is not set. Point it at PostgreSQL, for example "
            "postgresql+psycopg://user:password@host:5432/accessscan"
        )
    return normalise_url(url)


def normalise_url(url: str) -> str:
    """Select the installed psycopg 3 driver for a plain `postgres(ql)://` URL.

    Hosting providers hand out `postgres://...`. SQLAlchemy rejects that scheme, and it
    maps `postgresql://` to psycopg2, which is not installed.
    """
    scheme, sep, rest = url.partition("://")
    if sep and scheme in {"postgres", "postgresql"}:
        return f"postgresql+psycopg://{rest}"
    return url


def make_engine(url: str | URL, **kwargs: Any) -> Engine:
    """Create an engine. The app, the migrations and the tests all build engines here."""
    engine = create_engine(url, **kwargs)
    if engine.dialect.name == "sqlite":
        # SQLite ignores foreign keys unless each connection turns them on.
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@lru_cache(maxsize=1)
def _session_factory() -> sessionmaker[Session]:
    # pool_pre_ping replaces connections the server dropped while the instance sat idle.
    engine = make_engine(database_url(), pool_pre_ping=True)
    return sessionmaker(engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed when the response is sent."""
    with _session_factory()() as session:
        yield session
