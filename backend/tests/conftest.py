"""Shared fixtures.

Two fixtures fail closed. With `dns`, a host no test registered raises `gaierror` instead of
reaching the real resolver, so the suite can never make a live network call by accident.
With `_app_database` (autouse), the app talks to the test database in every test, so no
test can reach the database in DATABASE_URL.
"""

import ipaddress
import os
import socket
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from accessscan.cache import ScanCache
from accessscan.db import Base, get_session, make_engine, normalise_url
from accessscan.main import app, get_rate_limiter, get_scan_cache, settings
from accessscan.ratelimit import RateLimiter
from accessscan.scanner import parse

PUBLIC_IP = "93.184.216.34"
FIXTURES = Path(__file__).parent / "fixtures"
ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"
# An empty PostgreSQL database the suite may wipe, e.g. one from docker-compose (D32).
TEST_DATABASE_URL_ENV = "TEST_DATABASE_URL"


@pytest.fixture(scope="session")
def alembic_config():
    """Make an Alembic config that runs on `connection` or `url`, never on DATABASE_URL."""

    def _config(*, connection=None, url=None):
        config = Config(str(ALEMBIC_INI))
        config.attributes["configure_logger"] = False  # leave pytest's logging alone
        if connection is not None:
            config.attributes["connection"] = connection
        if url is not None:
            config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        return config

    return _config


@pytest.fixture(scope="session")
def _migrated_engine(alembic_config):
    """One database for the whole run. `alembic upgrade head` builds its schema, so every
    test runs on the schema the migration actually builds.

    By default this is an in-memory SQLite database. When TEST_DATABASE_URL is set, it is
    that PostgreSQL database instead.
    """
    url = os.environ.get(TEST_DATABASE_URL_ENV)
    if url:
        engine = make_engine(normalise_url(url))
    else:
        # StaticPool keeps one connection, which is the in-memory database itself.
        # check_same_thread=False, because FastAPI runs the handlers on worker threads.
        engine = make_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    with engine.begin() as connection:
        config = alembic_config(connection=connection)
        command.downgrade(config, "base")  # a reused PostgreSQL database starts empty
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_engine(_migrated_engine):
    """The test database, emptied again after each test."""
    yield _migrated_engine
    with _migrated_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


@pytest.fixture
def db_sessions(db_engine):
    """Session factory for the test database.

    Open a new session for each step. A read in the same session as the write could be
    answered from the identity map, without querying the database at all.
    """
    return sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
def db_session(db_sessions):
    with db_sessions() as session:
        yield session


@pytest.fixture(autouse=True)
def _app_database(db_sessions):
    def override():
        with db_sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override
    yield
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture(autouse=True)
def _app_state():
    """A fresh rate limiter and scan cache in every test, so no test inherits another's
    hits. A test that needs its own (a small limit, a fake clock) overrides these again."""
    limiter = RateLimiter(limit=settings.scan_rate_limit)
    cache = ScanCache()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_scan_cache] = lambda: cache
    yield
    app.dependency_overrides.pop(get_rate_limiter, None)
    app.dependency_overrides.pop(get_scan_cache, None)


class FakeClock:
    """A monotonic clock that moves only when the test calls `advance`."""

    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def run_rule():
    """Run one rule against an HTML snippet and return the issues it yields.

    The snippet goes through the scanner's own parse, so a rule sees the tree it sees in
    a real scan (D29, D46).
    """

    def _run(rule_fn, html):
        return list(rule_fn(parse(html)))

    return _run


@pytest.fixture
def fixture_html():
    """Read a whole-page fixture from tests/fixtures/."""

    def _read(name):
        return (FIXTURES / name).read_text(encoding="utf-8")

    return _read


@pytest.fixture
def dns(monkeypatch):
    """Fake `socket.getaddrinfo`. Tests populate it as `dns["host"] = ["1.2.3.4"]`."""
    table: dict[str, list[str]] = {}

    def fake_getaddrinfo(host, port, *_args, **_kwargs):
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        addresses = [str(literal)] if literal is not None else table.get(host, [])
        if not addresses:
            raise socket.gaierror(socket.EAI_NONAME, f"Name or service not known: {host}")
        infos = []
        for text in addresses:
            address = ipaddress.ip_address(text)
            if address.version == 6:
                infos.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (text, port, 0, 0)))
            else:
                infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (text, port)))
        return infos

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    return table
