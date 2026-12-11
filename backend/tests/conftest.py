"""Shared fixtures.

Two fixtures fail closed. With `dns`, a host no test registered raises `gaierror` instead of
reaching the real resolver, so the suite can never make a live network call by accident.
With `_app_database` (autouse), the app talks to the test database in every test, so no
test can reach the database in DATABASE_URL.
"""

import contextlib
import functools
import ipaddress
import os
import socket
import threading
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from accessscan import fetcher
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
        server = make_url(normalise_url(url))
        # Looked up now, because `dns` would make it fail in any test that opens a connection.
        server = server.update_query_dict({"hostaddr": socket.gethostbyname(server.host)})
        engine = make_engine(server)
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


class FakeDns(dict):
    """The answers to DNS lookups: `dns["example.com"] = ["93.184.216.34"]`.

    Any other name fails. For a name whose answer changes, give a function that returns the
    list; it is called for each lookup.
    """

    def __init__(self):
        super().__init__()
        self.lookups = []
        """The names looked up so far, in order."""

    def getaddrinfo(self, host, port, *_args, **_kwargs):
        if isinstance(host, str):
            # As the real one does. These rules (IDNA 2003) aren't the HTTP library's (D53).
            host = host.encode("idna")
        name = host.decode("ascii")
        try:
            addresses = [str(ipaddress.ip_address(name))]
        except ValueError:
            self.lookups.append(name)
            answer = self.get(name, [])
            addresses = answer() if callable(answer) else answer
        if not addresses:
            raise socket.gaierror(socket.EAI_NONAME, f"Name or service not known: {name}")
        infos = []
        for text in addresses:
            address = ipaddress.ip_address(text)
            if address.version == 6:
                infos.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (text, port, 0, 0)))
            else:
                infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (text, port)))
        return infos


@pytest.fixture
def dns(monkeypatch):
    """Fake `socket.getaddrinfo`. Tests populate it as `dns["host"] = ["1.2.3.4"]`."""
    fake = FakeDns()
    monkeypatch.setattr(socket, "getaddrinfo", fake.getaddrinfo)
    return fake


@pytest.fixture(scope="session", autouse=True)
def _reuse_tls_settings():
    """Load the list of trusted certificates once, and not for each of hundreds of fetches."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "create_ssl_context", functools.cache(httpx.create_ssl_context))
        yield


class LocalSite:
    """A web server on this machine, for tests that need real connections.

    Each connection runs `reply(connection, request)`.
    """

    def __init__(self):
        self.reply = lambda connection, request: None
        self.requests: list[bytes] = []
        self.dropped = threading.Event()
        """Set once the fetcher has closed a connection."""
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self._listener.close()

    def _accept(self):
        with contextlib.suppress(OSError):  # raised when the listener closes
            while True:
                connection, _ = self._listener.accept()
                threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        with connection, contextlib.suppress(OSError):
            request = connection.recv(65536)
            self.requests.append(request)
            self.reply(connection, request)
            connection.settimeout(5)
            with contextlib.suppress(ConnectionError):
                while connection.recv(65536):
                    pass
            self.dropped.set()


@pytest.fixture
def start_site():
    """Start a `LocalSite`. Every one is closed when the test ends."""
    sites = []

    def _start():
        sites.append(LocalSite())
        return sites[-1]

    yield _start
    for site in sites:
        site.close()


@pytest.fixture
def public_site(monkeypatch, dns, start_site):
    """A `LocalSite` that the fetcher takes for a public one, at `public_site.url`.

    It lifts the address and port checks. Where the checks themselves are being tested, see
    `internet` in test_fetcher_addresses.py instead.
    """
    site = start_site()
    monkeypatch.setattr(fetcher, "ALLOWED_PORTS", {site.port})
    monkeypatch.setattr(fetcher, "_is_internal", lambda address: False)
    dns["site.example.com"] = ["127.0.0.1"]
    site.url = f"http://site.example.com:{site.port}/"
    return site
