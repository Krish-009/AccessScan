"""Reports are public, so they leave out what may be private (D55).

The last section is the whole promise at once: a fake token in a scanned URL never reaches the
database, an API response or a log, however the site at that URL behaves.
"""

import logging
import re
import socket
import threading
import time
import uuid
import zlib
from datetime import UTC, datetime

import httpx
import pytest
import uvicorn
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from accessscan import fetcher
from accessscan.cache import ScanCache, cache_key
from accessscan.db import Base, ScanRow, SiteRow
from accessscan.fetcher import BlockedURLError, FetchError, fetch, parse_url
from accessscan.main import app, get_rate_limiter, get_scan_cache
from accessscan.models import HistoryEntry, ScanReport
from accessscan.privacy import HIDDEN, has_query, hide, public_url, secrets_in
from accessscan.ratelimit import RateLimiter
from accessscan.rules import registry
from accessscan.rules.registry import opening_tag_of, snippet_of
from accessscan.scanner import scan

client = TestClient(app)

PAGE = b"<!doctype html><html lang='en'><title>Hi</title><h1>Hi</h1></html>"


@pytest.fixture(autouse=True)
def _no_rate_limit():
    app.dependency_overrides[get_rate_limiter] = lambda: RateLimiter(limit=10_000)


def http(body=PAGE, status="200 OK", content_type="text/html", headers=""):
    """The bytes of a reply from a site."""
    head = f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
    return f"{head}{headers}\r\n".encode() + body


def redirect(location):
    return http(b"", "302 Found", headers=f"Location: {location}\r\n")


def serve(site, *replies):
    """Give each request the next of `replies`, and any after that the last one."""
    remaining = list(replies)

    def reply(connection, _request):
        connection.sendall(remaining.pop(0) if len(remaining) > 1 else remaining[0])

    site.reply = reply


def post(url):
    return client.post("/scans", json={"url": url})


# --------------------------------------------------------------------------------------
# The URL in a report
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://example.com/", "https://example.com/"),
        ("https://example.com/a/b.html", "https://example.com/a/b.html"),
        ("http://example.com:80/a", "http://example.com:80/a"),
        ("http://[2606:4700::1111]/a", "http://[2606:4700::1111]/a"),
        ("https://example.com/a?token=A", "https://example.com/a"),
        ("https://example.com?token=A", "https://example.com"),
        ("https://example.com/a?", "https://example.com/a"),
        ("https://example.com/a?b=1?c=2#d?e", "https://example.com/a"),
        ("https://example.com/a#access_token=A", "https://example.com/a"),
        ("https://example.com/a#/b?token=A", "https://example.com/a"),
        ("https://user:pass@example.com/a", "https://example.com/a"),
        ("https://user:p@ss@example.com/a@b", "https://example.com/a@b"),
        ("  https://example.com/a?token=A  ", "https://example.com/a"),
    ],
)
def test_a_report_shows_a_url_without_its_private_parts(url, shown):
    assert public_url(url) == shown
    assert public_url(shown) == shown


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a?b", True),
        ("https://example.com/?id=1#top", True),
        ("https://example.com/", False),
        ("https://example.com/?", False),
        ("https://example.com/#a?b", False),  # the "?" is part of the fragment
    ],
)
def test_a_query_string_is_recognised(url, expected):
    assert has_query(url) is expected


def test_a_report_cannot_be_made_with_a_query_string_in_its_url():
    # So neither can one be saved, or read back from a row that has one.
    common = {"id": "x", "url": "https://example.com/a?token=A", "score": 1}
    common["created_at"] = "2026-12-10T00:00:00Z"
    assert ScanReport(**common, host="h", duration_ms=1).url == "https://example.com/a"
    assert HistoryEntry(**common).url == "https://example.com/a"


def test_a_query_string_that_got_into_the_database_is_not_shown(db_session):
    row = ScanRow(id=uuid.uuid4(), url="https://example.com/a?token=A", score=1, duration_ms=1)
    row.created_at = datetime(2026, 12, 10, tzinfo=UTC)
    row.site = SiteRow(host="example.com")
    db_session.add(row)
    db_session.commit()

    assert client.get(f"/scans/{row.id}").json()["url"] == "https://example.com/a"
    [entry] = client.get("/sites/example.com/history").json()["scans"]
    assert entry["url"] == "https://example.com/a"


# --------------------------------------------------------------------------------------
# A hidden query string is marked as hidden
# --------------------------------------------------------------------------------------


def test_two_pages_that_differ_only_by_their_query_are_marked_in_the_history(public_site):
    serve(public_site, http())
    one, two, plain = (
        post(public_site.url + path).json() for path in ("item?id=1", "item?id=2", "item")
    )
    assert one["id"] != two["id"]
    assert one["url"] == two["url"] == plain["url"] == f"{public_site.url}item"
    assert [report["query_hidden"] for report in (one, two, plain)] == [True, True, False]

    assert client.get(f"/scans/{one['id']}").json()["query_hidden"] is True
    history = client.get("/sites/site.example.com/history").json()["scans"]
    marks = {entry["id"]: entry["query_hidden"] for entry in history}
    assert marks == {one["id"]: True, two["id"]: True, plain["id"]: False}


@pytest.mark.parametrize(
    ("typed", "target"),
    [
        pytest.param("a?token=A", "/b", id="typed"),
        pytest.param("a", "/b?token=A", id="redirected"),
        pytest.param("a?token=A", "/b?token=A", id="both"),
    ],
)
def test_it_is_marked_whether_it_was_typed_or_came_from_a_redirect(public_site, typed, target):
    serve(public_site, redirect(target), http())
    report = post(public_site.url + typed).json()
    assert report["url"] == f"{public_site.url}b"
    assert report["query_hidden"] is True


def test_a_fragment_is_dropped_but_is_not_a_query_string(public_site):
    serve(public_site, http())
    report = post(f"{public_site.url}a#section").json()
    assert report["url"] == f"{public_site.url}a"
    assert report["query_hidden"] is False


# --------------------------------------------------------------------------------------
# The cache
# --------------------------------------------------------------------------------------


def test_one_persons_report_is_not_given_to_someone_with_another_token(public_site):
    serve(public_site, http())
    mine = post(f"{public_site.url}account?token=AAAA")
    theirs = post(f"{public_site.url}account?token=BBBB")
    nobodys = post(f"{public_site.url}account")
    assert {r.headers["X-Cache"] for r in (mine, theirs, nobodys)} == {"MISS"}
    assert len({r.json()["id"] for r in (mine, theirs, nobodys)}) == 3

    again = post(f"{public_site.url}account?token=AAAA")
    assert again.headers["X-Cache"] == "HIT"
    assert again.json() == mine.json()


def test_the_cache_holds_a_hash_of_the_url_and_the_reports_id(public_site):
    cache = ScanCache()
    app.dependency_overrides[get_scan_cache] = lambda: cache
    serve(public_site, http())
    report = post(f"{public_site.url}account?token=AAAA").json()

    [(key, (_expires, value))] = cache._entries.items()
    assert re.fullmatch(r"[0-9a-f]{64}", key)
    assert key == cache_key(f"{public_site.url}account?token=AAAA")
    assert value == report["id"]


# --------------------------------------------------------------------------------------
# A username or password in the URL
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "login",
    ["user:hunter22", "user", "user:", ":hunter22", "us%40er:hunter22", "a@b:hunter22", "a:b:c"],
)
@pytest.mark.parametrize("scheme", ["http", "https"])
def test_a_url_with_a_login_is_a_400(dns, scheme, login):
    response = post(f"{scheme}://{login}@example.com/")
    assert response.status_code == 400
    assert "username or password" in response.json()["detail"]
    assert "hunter22" not in response.text
    assert dns.lookups == []


@pytest.mark.parametrize("login", ["user:hunter22", "user", ":hunter22"])
@pytest.mark.parametrize("before_it", ["http://", "//"])
def test_a_redirect_to_a_url_with_a_login_is_a_400(public_site, login, before_it):
    target = public_site.url.removeprefix("http://")
    serve(public_site, redirect(f"{before_it}{login}@{target}private"), http())
    response = post(public_site.url)
    assert response.status_code == 400
    assert "redirects to a URL" in response.json()["detail"]
    assert "username or password" in response.json()["detail"]
    assert "hunter22" not in response.text
    assert len(public_site.requests) == 1


@pytest.mark.parametrize(
    "url",
    ["http://user:hunter22/x@example.com/", "http://user:hunter22?x@example.com/"],
)
def test_a_password_that_breaks_the_url_is_not_quoted_back(url):
    # The "/" or "?" ends the host, so the parser takes the password for a port.
    with pytest.raises(BlockedURLError) as caught:
        parse_url(url)
    assert str(caught.value) == "That URL is not valid: Invalid port."


# --------------------------------------------------------------------------------------
# HTML snippets
# --------------------------------------------------------------------------------------


def snippet(html):
    return snippet_of(BeautifulSoup(html, "lxml").body.contents[0])


@pytest.mark.parametrize(
    ("html", "shown"),
    [
        # Query strings, in attributes that hold a URL
        ('<a href="/a?token=A">x</a>', '<a href="/a?[hidden]">x</a>'),
        ('<a href="?token=A">x</a>', '<a href="?[hidden]">x</a>'),
        ('<a href="/a?A">x</a>', '<a href="/a?[hidden]">x</a>'),
        ('<a href="/a?b=1#top">x</a>', '<a href="/a?[hidden]">x</a>'),
        ('<a href="/a?to=John Smith&t=A">x</a>', '<a href="/a?[hidden]">x</a>'),
        ("<a href=\"/a?q='A'\">x</a>", '<a href="/a?[hidden]">x</a>'),
        ('<a href="/a#access_token=A">x</a>', '<a href="/a#[hidden]">x</a>'),
        ('<img src="https://e.com/a.gif?t=A"/>', '<img src="https://e.com/a.gif?[hidden]"/>'),
        ('<form action="/a?t=A"></form>', '<form action="/a?[hidden]"></form>'),
        ('<video poster="/a?t=A"></video>', '<video poster="/a?[hidden]"></video>'),
        # and anywhere else
        (
            '<img srcset="/a.png?t=A 1x, /b.png?t=A 2x"/>',
            '<img srcset="/a.png?[hidden] 1x, /b.png?[hidden] 2x"/>',
        ),
        ('<a data-next="/a?t=A">x</a>', '<a data-next="/a?[hidden]">x</a>'),
        ("<a onclick=\"go('/a?t=A')\">x</a>", "<a onclick=\"go('/a?[hidden]')\">x</a>"),
        ('<p style="background:url(/a?t=A)">x</p>', '<p style="background:url(/a?[hidden]">x</p>'),
        ("<p>See https://e.com/a?t=A for more</p>", "<p>See https://e.com/a?[hidden] for more</p>"),
        ("<p><!-- /a?t=A --></p>", "<p><!-- /a?[hidden] --></p>"),
        ("<p>/a?/reset/A</p>", "<p>/a?[hidden]</p>"),
        # value attributes
        ('<input value="Ann Lee"/>', '<input value="[hidden]"/>'),
        ('<input VALUE="A"/>', '<input value="[hidden]"/>'),
        ('<input type="submit" value="Go"/>', '<input type="submit" value="[hidden]"/>'),
        (
            '<select><option value="A">One</option></select>',
            '<select><option value="[hidden]">One</option></select>',
        ),
        ('<button value="A"></button>', '<button value="[hidden]"></button>'),
        ("<textarea>Ann Lee</textarea>", "<textarea>[hidden]</textarea>"),
    ],
)
def test_a_snippet_hides_what_may_be_private(html, shown):
    assert snippet(html) == shown


@pytest.mark.parametrize(
    "html",
    [
        '<a class="a b" href="/a/b.html#top">Read more</a>',
        '<a href="/a?">x</a>',
        "<p>Ready? Go! What?! (Why?) Really?? Yes?</p>",
        '<p title="Ready?">x</p>',
        '<input type="button" value=""/>',  # the empty value is what is wrong with it
        '<input value=" "/>',
        "<textarea></textarea>",
        '<input name="value" placeholder="value" type="text"/>',
        "<p>a &lt; b &amp; c</p>",
        "<p><b>x</b><br/>y</p>",
        '<img alt="A &quot;quote&quot; and an \'apostrophe\'" src="a.png"/>',
    ],
)
def test_the_rest_of_a_snippet_is_as_it_was(html):
    element = BeautifulSoup(html, "lxml").body.contents[0]
    assert snippet_of(element) == str(element)


def test_an_opening_tag_is_cleaned_too():
    html = '<body class="a b" data-u="/a?t=A" background="/b?t=A" value="A"><p>x</p></body>'
    assert opening_tag_of(BeautifulSoup(html, "lxml").body) == (
        '<body class="a b" data-u="/a?[hidden]" background="/b?[hidden]" value="[hidden]">'
    )


def test_hiding_happens_before_a_snippet_is_cut_to_length():
    # Cut first, and the start of the token would show: no rule recognises half a token.
    for before in range(150, 200):
        page = f'<a href="/{"x" * before}" title="abcdefghijklmnop">here</a>'
        [issue] = [i for i in scan(page, ["abcdefghijklmnop"]) if i.rule_id == "link-vague-text"]
        assert "title" in issue.snippet or issue.snippet.endswith("…")
        assert "abc" not in issue.snippet


def test_a_huge_snippet_is_cleaned_quickly():
    # Every "?" starts something that could be a query string.
    element = BeautifulSoup(f"<p>{'?a ' * 600_000}</p>", "lxml").p
    started = time.monotonic()
    assert snippet_of(element).startswith("<p>?[hidden] ?[hidden]")
    assert time.monotonic() - started < 2


# --------------------------------------------------------------------------------------
# A page that repeats the secrets in its own URL
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://e.com/a?token=abcdefgh", ["abcdefgh"]),
        ("https://e.com/a?x=1&token=abcdefgh&y=2", ["abcdefgh"]),
        ("https://e.com/a?abcdefgh", ["abcdefgh"]),  # no name
        ("https://e.com/a?token=abcdefg==", ["abcdefg=="]),  # base64
        ("https://e.com/a#access_token=abcdefgh", ["abcdefgh"]),
        ("https://e.com/a?m=ann%40e.com", ["ann%40e.com", "ann@e.com"]),
        ("https://e.com/a?n=Ann+M+Lee", ["Ann+M+Lee", "Ann M Lee"]),
        ("https://e.com/a?n=Tom%26Jerry", ["Tom%26Jerry", "Tom&amp;Jerry", "Tom&Jerry"]),
        ("https://e.com/a?a=abcdefgh&b=abcdefghij", ["abcdefghij", "abcdefgh"]),
        # Not secrets
        ("https://e.com/a?id=1&lang=en", []),  # too short
        ("https://e.com/a?access_token=", ["access_token"]),  # no value, so the name counts
        ("https://e.com/a?next=/account/home", []),  # an address
        ("https://e.com/a#introduction", []),  # a place on the page
        ("https://e.com/abcdefgh", []),  # the path can't be told apart from any other
    ],
)
def test_the_secrets_in_a_url(url, expected):
    assert sorted(secrets_in([url])) == sorted(expected)


def test_secrets_are_hidden_longest_first():
    secrets = secrets_in(["https://e.com/?a=abcdefgh", "https://e.com/?b=abcdefghij"])
    assert hide("abcdefghij abcdefgh", secrets) == f"{HIDDEN} {HIDDEN}"


def test_a_redirect_with_thousands_of_values_cannot_slow_a_scan_down():
    many = "https://e.com/?" + "&".join(f"k{n}=value-number-{n}" for n in range(5_000))
    secrets = secrets_in(["https://e.com/?token=typed-by-the-user", many])
    assert len(secrets) <= 40
    assert "typed-by-the-user" in secrets  # it came first


def test_a_secret_the_page_repeats_is_hidden_in_its_snippets(public_site):
    body = b"<html lang='en'><title>Hi</title><h1>Hi</h1><a href='/x' data-who='ann@e.com'>here</a>"
    serve(public_site, http(body))
    [issue] = post(f"{public_site.url}bye?email=ann%40e.com").json()["issues"]
    assert issue["snippet"] == '<a data-who="[hidden]" href="/x">here</a>'

    # It's only a secret because it was in the URL.
    [issue] = post(f"{public_site.url}bye").json()["issues"]
    assert "ann@e.com" in issue["snippet"]


def test_secrets_are_not_remembered_for_the_next_page():
    html = "<a href='/abcdefgh'>here</a>"
    assert "abcdefgh" not in str(scan(html, ["abcdefgh"]))
    assert "abcdefgh" in snippet(html)
    assert "abcdefgh" in str(scan(html))


def test_hiding_secrets_does_not_change_what_is_found(fixture_html):
    html = fixture_html("broken_page.html")
    # Words that the rules look for, as if they had been in the query string.
    hidden = scan(html, ["viewport", "user-scalable", "textarea", "click here", "click"])
    found = scan(html)
    assert [i.rule_id for i in hidden] == [i.rule_id for i in found]


# --------------------------------------------------------------------------------------
# Every rule's snippets
# --------------------------------------------------------------------------------------

TOKEN = "s3cret-t0ken-9f8e7d6c"
TOKEN_2 = "s3ssion-2b4a6c8e0f"  # one that the site itself adds, in a redirect

# Pages that break every rule, with the token in each element that gets reported.
TAG = f'data-token="{TOKEN}" data-next="/n?token={TOKEN}" onclick="go(\'{TOKEN_2}\')"'
BROKEN_PAGES = [
    f"""<!doctype html><html {TAG}><head {TAG}><title {TAG}> </title>
    <meta {TAG} name="viewport" content="user-scalable=no"></head>
    <body {TAG}>
    <h2>{TOKEN}</h2><h4 {TAG}>{TOKEN}</h4>
    <img {TAG} src="/a.gif?token={TOKEN}" srcset="/a.gif?token={TOKEN} 2x">
    <a {TAG} href="/reset?token={TOKEN}"></a>
    <a {TAG} href="#token={TOKEN}">here</a>
    <a href="/bye?t={TOKEN}"><!-- {TOKEN} -->more</a>
    <button {TAG}><!-- {TOKEN} --></button>
    <input type="text" name="token" value="{TOKEN}">
    <select><option value="{TOKEN}">{TOKEN}</option></select>
    <textarea>{TOKEN}</textarea>
    <iframe src="/f?token={TOKEN}"></iframe>
    <video src="/v?token={TOKEN}" controls></video>
    <table><tr><td>{TOKEN}</td><td>{TOKEN_2}</td></tr></table>
    </body></html>""",
    f"<!doctype html><html lang='en'><head {TAG}></head><body><h1>A</h1><h1>{TOKEN}</h1></body>",
]
ALL_RULE_IDS = {
    *("image-alt", "link-name", "link-vague-text", "form-label", "button-name", "html-lang"),
    *("document-title", "heading-order", "page-h1", "frame-title", "meta-viewport"),
    *("video-caption", "table-headers"),
}


def test_no_rule_shows_the_token():
    issues = [issue for page in BROKEN_PAGES for issue in scan(page, [TOKEN, TOKEN_2])]
    assert {issue.rule_id for issue in issues} == ALL_RULE_IDS
    for issue in issues:
        assert TOKEN not in issue.model_dump_json()
        assert TOKEN_2 not in issue.model_dump_json()


def test_every_rule_would_show_it_otherwise(monkeypatch):
    # Or the test above would prove nothing.
    monkeypatch.setattr(registry, "public_markup", lambda markup: markup)
    monkeypatch.setattr(registry, "public_attribute", lambda _name, value: value)
    monkeypatch.setattr(registry, "HIDDEN", TOKEN)  # what a <textarea> shows
    issues = [issue for page in BROKEN_PAGES for issue in scan(page)]
    assert {issue.rule_id for issue in issues} == ALL_RULE_IDS
    for issue in issues:
        assert TOKEN in issue.snippet, issue


# --------------------------------------------------------------------------------------
# The token never gets out
# --------------------------------------------------------------------------------------


class Everything:
    """All that the app says and saves during a test, with every log at its most detailed."""

    def __init__(self, engine, caplog, capfd):
        self.engine, self.caplog, self.capfd = engine, caplog, capfd
        self.replies = []
        self.statements = []
        self.client = httpx.Client(trust_env=False, verify=False, timeout=20)
        self.stop_server = lambda: None
        caplog.set_level(1)

    def ask(self, method, url, **kwargs):
        reply = self.client.request(method, url, **kwargs)
        self.replies.append(f"{reply.status_code} {reply.headers} {reply.text}")
        return reply

    def record_sql(self, _connection, _cursor, statement, parameters, *_):
        self.statements.append(f"{statement} {parameters}")

    def logs(self):
        self.stop_server()  # it may still be writing them
        return self.caplog.text

    def rows(self):
        with self.engine.connect() as connection:
            tables = Base.metadata.sorted_tables
            return [
                str(tuple(row)) for table in tables for row in connection.execute(select(table))
            ]

    def assert_clean(self):
        """Fail if either token is in any of it."""
        logs = [self.logs(), *self.capfd.readouterr()]
        for text in (*self.rows(), *self.statements, *self.replies, *logs):
            assert TOKEN not in text
            assert TOKEN_2 not in text


@pytest.fixture
def everything(caplog, capfd, db_engine):
    recorder = Everything(db_engine, caplog, capfd)
    event.listen(db_engine, "before_cursor_execute", recorder.record_sql)
    yield recorder
    event.remove(db_engine, "before_cursor_execute", recorder.record_sql)
    recorder.client.close()


@pytest.fixture
def api(everything):
    """The address of the API on a real server, because that has logs of its own."""
    listener = socket.create_server(("127.0.0.1", 0))
    config = uvicorn.Config(app, log_config=None, log_level="trace", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()

    def stop():
        server.should_exit = True
        thread.join(timeout=10)

    everything.stop_server = stop
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    stop()


@pytest.mark.parametrize("page", BROKEN_PAGES, ids=["first-page", "second-page"])
@pytest.mark.parametrize(
    ("typed", "redirects"),
    [
        pytest.param(f"reset?token={TOKEN}", [], id="query"),
        pytest.param(f"reset?{TOKEN}", [], id="query-with-no-name"),
        pytest.param(f"reset?token={TOKEN}#{TOKEN}", [], id="query-and-fragment"),
        pytest.param(f"reset?token={TOKEN}", ["/done"], id="redirect-drops-it"),
        pytest.param(f"reset?token={TOKEN}", [f"/done?token={TOKEN}"], id="redirect-keeps-it"),
        pytest.param(
            f"reset?token={TOKEN}", [f"/reset/{TOKEN}"], id="redirect-puts-it-in-the-path"
        ),
        pytest.param(
            f"reset?token={TOKEN}",
            [f"/a?s={TOKEN_2}", f"/b#s={TOKEN_2}", "/c"],
            id="redirects-add-another",
        ),
    ],
)
def test_the_token_never_gets_out(public_site, api, everything, page, typed, redirects):
    # `TOKEN_2` is in the page either way. It's a secret only if it was in a URL.
    if not any(TOKEN_2 in target for target in redirects):
        page = page.replace(TOKEN_2, "x")
    replies = [redirect(target) for target in redirects] + [http(page.encode())]
    serve(public_site, *replies)

    scanned = everything.ask("POST", f"{api}/scans", json={"url": public_site.url + typed})
    assert scanned.status_code == 200, scanned.text
    report = scanned.json()
    assert report["query_hidden"] is True
    assert report["issues"]
    saved = everything.ask("GET", f"{api}/scans/{report['id']}")
    assert saved.json() == report
    history = everything.ask("GET", f"{api}/sites/{report['host']}/history")
    assert [entry["id"] for entry in history.json()["scans"]] == [report["id"]]
    again = everything.ask("POST", f"{api}/scans", json={"url": public_site.url + typed})
    assert again.headers["X-Cache"] == "HIT"

    # The site was sent the token, or this would prove nothing.
    assert TOKEN.encode() in public_site.requests[0]
    assert '"POST /scans HTTP/1.1" 200' in everything.logs()
    assert any("INSERT INTO scans" in statement for statement in everything.statements)
    assert len(everything.rows()) >= 3  # a site, a scan and its issues
    everything.assert_clean()


def never_answer(connection, _request):
    time.sleep(1)


def hang_up(connection, _request):
    connection.close()


def repeat_the_request(connection, request):
    # Not HTTP, so the error from the HTTP library quotes it.
    connection.sendall(request)


FAILURES = {
    "not-found": http(b"", "404 Not Found"),
    "not-a-page": http(b"%PDF", content_type="application/pdf"),
    "too-large": http(b"x" * (fetcher.MAX_BODY_BYTES + 1)),
    "damaged": http(b"x" * 50, headers="Content-Encoding: gzip\r\n"),
    "incomplete": http(zlib.compress(PAGE)[:-9], headers="Content-Encoding: deflate\r\n"),
    "compressed-twice": http(headers="Content-Encoding: gzip, gzip\r\n"),
    "compressed-oddly": http(headers="Content-Encoding: br\r\n"),
    "redirect-to-nowhere": http(b"", "302 Found"),
    "redirect-to-itself": redirect(f"/reset?token={TOKEN}"),
    "redirect-then-not-found": [redirect(f"/r?s={TOKEN_2}"), http(b"", "404 Not Found")],
    "redirect-to-a-path": [redirect(f"/r/{TOKEN}"), http(b"", "404 Not Found")],
    "redirect-to-a-private-address": redirect(f"http://private.example.com/?s={TOKEN_2}"),
    "redirect-to-an-unknown-host": redirect(f"http://unknown.example.com/?s={TOKEN_2}"),
    "redirect-to-another-port": redirect(f"http://site.example.com:1/?s={TOKEN_2}"),
    "redirect-to-a-login": redirect(f"http://user:{TOKEN_2}@site.example.com/"),
    "redirect-to-a-broken-login": redirect(f"http://user:{TOKEN_2}/@site.example.com/"),
    "redirect-to-a-mailbox": redirect(f"mailto:a@example.com?subject={TOKEN_2}"),
    "redirect-to-nonsense": redirect(f"http://[?s={TOKEN_2}"),
    "no-answer": never_answer,
    "hangs-up": hang_up,
    "not-http": repeat_the_request,
}


@pytest.mark.parametrize("failure", FAILURES)
def test_the_token_is_not_in_any_error(public_site, dns, monkeypatch, api, everything, failure):
    monkeypatch.setattr(fetcher, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(fetcher, "_is_internal", lambda address: str(address) == "10.0.0.5")
    monkeypatch.setattr(fetcher, "ALLOWED_PORTS", {public_site.port, 80})
    dns["private.example.com"] = ["10.0.0.5"]
    replies = FAILURES[failure]
    if callable(replies):
        public_site.reply = replies
    else:
        serve(public_site, *([replies] if isinstance(replies, bytes) else replies))

    url = f"{public_site.url}reset?token={TOKEN}"
    response = everything.ask("POST", f"{api}/scans", json={"url": url})
    assert response.status_code == 400
    assert response.json()["detail"]
    assert TOKEN.encode() in public_site.requests[0]
    assert '"POST /scans HTTP/1.1" 400' in everything.logs()
    assert everything.rows() == []
    everything.assert_clean()


@pytest.mark.parametrize(
    "url",
    [
        f"ftp://example.com/?token={TOKEN}",
        f"http://example.com:8080/?token={TOKEN}",
        f"http://[?token={TOKEN}",
        f"http://exa mple.com/?token={TOKEN}",
        f"http://127.0.0.1/?token={TOKEN}",
        f"http://unknown.example.com/?token={TOKEN}",
        f"example.com?token={TOKEN}",
        f"http://example.com/?token={TOKEN}\x00",
        f"http://user:{TOKEN}@example.com/",
        f"http://user:{TOKEN}/@example.com/",
        f"http://example.com/?token={TOKEN}&x={'a' * 2048}",  # too long, so a 422
    ],
)
def test_the_token_is_not_in_the_error_for_a_url_that_is_refused(dns, api, everything, url):
    response = everything.ask("POST", f"{api}/scans", json={"url": url})
    assert response.status_code in {400, 422}
    everything.assert_clean()


def test_the_token_is_not_in_the_log_of_a_crash(public_site, monkeypatch, api, everything):
    # Two scans with one id: the second can't be saved. The log of that has the SQL in it, with
    # every value that was being saved.
    serve(public_site, http(BROKEN_PAGES[0].replace(TOKEN_2, "x").encode()))
    monkeypatch.setattr("accessscan.main.uuid.uuid4", lambda: uuid.UUID(int=1))
    for path, status in (("first", 200), ("second", 500)):
        url = f"{public_site.url}{path}?token={TOKEN}"
        assert everything.ask("POST", f"{api}/scans", json={"url": url}).status_code == status

    assert "IntegrityError" in everything.logs()
    assert f"{public_site.url}second" in everything.logs()
    everything.assert_clean()


def test_the_http_library_would_log_the_token_if_it_could(public_site, caplog):
    # Or the checks of the logs above would prove nothing.
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore"):
        caplog.set_level(logging.DEBUG, logger=name)
    serve(public_site, redirect(f"/done?s={TOKEN_2}"), http())
    fetch(f"{public_site.url}?token={TOKEN}")
    assert TOKEN in caplog.text
    assert TOKEN_2 in caplog.text


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (redirect("http://example.com:abc/"), "Invalid URL in location header."),
        (b"hello\r\n\r\n", "illegal status line."),
        (b"", "Server disconnected without sending a response."),
    ],
)
def test_an_error_still_says_what_went_wrong(public_site, reply, reason):
    public_site.reply = lambda connection, _request: (connection.sendall(reply), connection.close())
    with pytest.raises(FetchError) as caught:
        fetch(public_site.url)
    assert str(caught.value) == f"Could not fetch {public_site.url}: {reason}"


def test_an_error_still_says_which_page_it_is_about(public_site):
    serve(public_site, http(b"", "404 Not Found"))
    with pytest.raises(FetchError) as caught:
        fetch(f"{public_site.url}a/b?token={TOKEN}")
    assert str(caught.value) == f"{public_site.url}a/b returned HTTP 404."
