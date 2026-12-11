"""A malformed URL is refused with a reason, wherever it comes from (D54).

It can be the URL a user typed, which must be a 400 and not a 500, or the target of a redirect,
which can be any bytes a server likes to send.
"""

import contextlib
import json
import random

import pytest
from fastapi.testclient import TestClient

from accessscan.cache import cache_key
from accessscan.fetcher import BlockedURLError, FetchError, fetch, parse_url
from accessscan.main import app, get_rate_limiter
from accessscan.ratelimit import RateLimiter

client = TestClient(app, raise_server_exceptions=False)  # so a crash is a 500, as for a user

PAGE = b"<!doctype html><html lang='en'><title>Hi</title><p>Hello</p></html>"
PAGE_REPLY = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n" % len(PAGE)

HALF_A_CHARACTER = "\ud800"  # the first half of a two-part Unicode character, alone

# What each URL gets told. All of them are refused before any lookup.
MALFORMED = [
    # Square brackets, which are only for IPv6 addresses
    pytest.param("http://[", "not valid", id="bracket-open"),
    pytest.param("http://]/", "not valid", id="bracket-close"),
    pytest.param("http://[]/", "not valid", id="brackets-empty"),
    pytest.param("http://[::1", "not valid", id="brackets-unclosed"),
    pytest.param("http://[::1]extra/", "not valid", id="brackets-then-text"),
    pytest.param("http://[example.com]/", "not valid", id="brackets-around-a-name"),
    pytest.param("http://[2606:4700::1111%eth0]/", "not valid", id="ipv6-with-a-network-card"),
    pytest.param("http://2606:4700::1111/", "not valid", id="ipv6-without-brackets"),
    # Ports
    pytest.param("http://example.com:abc/", "not valid", id="port-of-letters"),
    pytest.param("http://example.com:80:80/", "not valid", id="two-ports"),
    pytest.param("http://example.com:99999/", "ports 80 and 443", id="port-too-high"),
    pytest.param("http://example.com:-80/", "ports 80 and 443", id="port-negative"),
    pytest.param("http://example.com:0/", "ports 80 and 443", id="port-zero"),
    # Host names that can't exist
    pytest.param(f"http://{'a' * 64}.com/", "not valid", id="host-part-over-63-characters"),
    pytest.param(f"http://{'a.' * 130}com/", "not valid", id="host-over-253-characters"),
    pytest.param("http://example..com/", "not valid", id="host-with-two-dots"),
    pytest.param("http://.example.com/", "not valid", id="host-starting-with-a-dot"),
    pytest.param("http://example.com../", "not valid", id="host-ending-with-two-dots"),
    pytest.param("http://./", "not valid", id="host-of-one-dot"),
    pytest.param("http://exa mple.com/", "not valid", id="host-with-a-space"),
    pytest.param("http://example.com\\path", "not valid", id="host-with-a-backslash"),
    pytest.param("http://ex%61mple.com/", "not valid", id="host-percent-encoded"),
    pytest.param("http://<b>.com/", "not valid", id="host-with-a-tag"),
    pytest.param("http://256.256.256.256/", "not valid", id="ipv4-out-of-range"),
    # International host names
    pytest.param("http://☃.example.com/", "not valid", id="international-symbol"),
    pytest.param("http://exa​mple.com/", "not valid", id="international-invisible"),
    pytest.param("http://example.com℀/", "not valid", id="international-lookalike"),
    pytest.param(f"http://{'ü' * 70}.com/", "not valid", id="international-too-long"),
    pytest.param("http://xn--/", "not valid", id="international-coded-empty"),
    pytest.param("http://xn--a.example.com/", "not valid", id="international-coded-wrongly"),
    # Control characters, and text that isn't valid Unicode
    pytest.param("http://example.com/\x00", "not valid", id="null-character"),
    pytest.param("http://exa\tmple.com/", "not valid", id="tab"),
    pytest.param("http://example.com/a\r\nHost: evil", "not valid", id="line-break"),
    pytest.param(f"http://{HALF_A_CHARACTER}.com/", "not valid", id="half-a-character-in-host"),
    pytest.param(f"http://example.com/{HALF_A_CHARACTER}", "not valid", id="half-in-path"),
    pytest.param(f"http://example.com/?{HALF_A_CHARACTER}", "not valid", id="half-in-query"),
    pytest.param(f"http://example.com/#{HALF_A_CHARACTER}", "not valid", id="half-in-fragment"),
    # Parts missing, or the wrong kind of URL
    pytest.param("http://", "no host", id="no-host"),
    pytest.param("http:///path", "no host", id="no-host-but-a-path"),
    pytest.param("http://:80/", "no host", id="no-host-but-a-port"),
    pytest.param("http:example.com", "no host", id="no-slashes"),
    pytest.param("example.com", "no scheme", id="no-scheme"),
    pytest.param("://", "no scheme", id="only-punctuation"),
    pytest.param(" ", "no scheme", id="only-a-space"),
    pytest.param("mailto:a@example.com", "not 'mailto'", id="mailto"),
    pytest.param("javascript:alert(1)", "not 'javascript'", id="javascript"),
    pytest.param("http://a:b@c:d@example.com/", "username or password", id="two-at-signs"),
]


@pytest.fixture(autouse=True)
def _no_rate_limit():
    app.dependency_overrides[get_rate_limiter] = lambda: RateLimiter(limit=10_000)


def post(url):
    # Encoded here, because the test client's own encoder refuses half a character.
    return client.post(
        "/scans", content=json.dumps({"url": url}), headers={"Content-Type": "application/json"}
    )


# --------------------------------------------------------------------------------------
# A URL someone typed
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("url", "reason"), MALFORMED)
def test_a_malformed_url_is_a_400_with_a_reason(dns, url, reason):
    response = post(url)
    assert response.status_code == 400
    assert reason in response.json()["detail"]
    assert dns.lookups == []


@pytest.mark.parametrize(("url", "reason"), MALFORMED)
def test_the_fetcher_refuses_it_too(dns, url, reason):
    # The API reads the URL before it fetches, so the test above never gets this far.
    with pytest.raises(BlockedURLError, match=reason):
        fetch(url)
    assert dns.lookups == []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(rb'{"url": ["\ud800"]}', id="half-a-character-in-a-list"),
        pytest.param(b'{"url": NaN}', id="not-a-number"),
        pytest.param(b'{"url": null}', id="null"),
        pytest.param(b'{"url": 1}', id="a-number"),
        pytest.param(b'{"url": ""}', id="empty"),
        pytest.param(b"{}", id="missing"),
        pytest.param(b"{", id="not-json"),
    ],
)
def test_a_url_that_is_not_text_of_the_right_length_is_a_422(body):
    response = client.post("/scans", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"]


def test_half_a_character_is_a_400_even_when_the_url_is_too_long():
    assert post(HALF_A_CHARACTER * 2049).status_code == 400


def test_a_host_that_makes_dns_itself_fail_is_a_fetch_error(dns):
    # Not every failed lookup is a `gaierror`.
    def broken():
        raise OSError("too many open files")

    dns["example.com"] = broken
    with pytest.raises(FetchError):
        fetch("http://example.com/")


# --------------------------------------------------------------------------------------
# URLs that look odd but are fine
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("HTTP://EXAMPLE.COM/", "example.com"),
        ("http://example.com./", "example.com."),
        ("http://exa_mple.example.com/", "exa_mple.example.com"),
        ("http://-.example.com/", "-.example.com"),
        ("http://xn--bcher-kva.example.com/", "xn--bcher-kva.example.com"),
        ("http://bücher.example.com/", "xn--bcher-kva.example.com"),
        (f"http://{'a' * 63}.com/", f"{'a' * 63}.com"),
        (f"http://{'a.' * 125}com/", f"{'a.' * 125}com"),  # 253 characters
        ("http://[2606:4700::1111]/", "2606:4700::1111"),
        ("http://example.com:80/", "example.com"),
        ("http://example.com/%zz", "example.com"),
        ("http://example.com/[a]|b^c`d{e}", "example.com"),
        ("http://example.com?a=[1]&b=http://[", "example.com"),
        ("  http://example.com/  ", "example.com"),
    ],
)
def test_an_unusual_but_valid_url_is_accepted(url, host):
    assert parse_url(url).raw_host.decode() == host


def test_a_url_pasted_with_spaces_around_it_is_fetched(public_site):
    public_site.reply = lambda connection, _request: connection.sendall(PAGE_REPLY + PAGE)
    assert fetch(f"  {public_site.url}\n").url == public_site.url


# --------------------------------------------------------------------------------------
# A redirect
# --------------------------------------------------------------------------------------


def redirect_to(site, location):
    """Redirect the first request to `location`, which is bytes. Any other gets a page."""
    redirect = b"HTTP/1.1 302 Found\r\nLocation: " + location + b"\r\nConnection: close\r\n\r\n"
    site.reply = lambda connection, _request: connection.sendall(
        redirect if len(site.requests) == 1 else PAGE_REPLY + PAGE
    )


# The groups left out can't be sent in a header, or aren't malformed as the target of a redirect:
# "example.com" is then a page on the same site. Some of each are in the test after this one.
BAD_TARGETS = [
    pytest.param(case.values[0], id=case.id)
    for case in MALFORMED
    if not case.id.startswith(("null", "tab", "line", "half", "no-", "only-"))
]


@pytest.mark.parametrize("target", BAD_TARGETS)
def test_a_redirect_to_a_malformed_url_is_refused(public_site, dns, target):
    redirect_to(public_site, target.encode())
    with pytest.raises(FetchError) as caught:
        fetch(public_site.url)
    assert public_site.url in str(caught.value)  # it says which page is to blame
    assert dns.lookups == ["site.example.com"]
    assert len(public_site.requests) == 1


@pytest.mark.parametrize(
    "target",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"http:", id="only-a-scheme"),
        pytest.param(b"://", id="only-punctuation"),
        pytest.param(b"http:example.com", id="no-slashes"),
        pytest.param(b"http:///path", id="no-host"),
        pytest.param(b"http://exa mple.com/", id="space"),
        pytest.param(b"http://exa\tmple.com/", id="tab"),
        pytest.param(b"\xff\xfe\xfd", id="not-utf-8"),
        pytest.param(b"http://\xff\xfe.com/", id="host-not-utf-8"),
        pytest.param(b"http://\xed\xa0\x80.com/", id="half-a-character"),
        pytest.param(b"http://example.com:" + b"9" * 5000 + b"/", id="very-long-port"),
        pytest.param(b"http://" + b"a" * 60_000 + b".com/", id="very-long-host"),
        pytest.param(b"http://example.com/" + b"a" * 70_000, id="very-long-path"),
        pytest.param(b"tel:123", id="tel"),
        pytest.param(b"data:text/html,<p>Hi", id="data"),
        pytest.param(b"about:blank", id="about"),
        pytest.param(b"blob:http://example.com/1", id="blob"),
        pytest.param(b"http://user:pass@site.example.com/", id="password"),
    ],
)
def test_a_redirect_to_nonsense_never_crashes(public_site, target):
    # Some of these mean a page on the same site, so it's fine if the fetch succeeds.
    redirect_to(public_site, target)
    with contextlib.suppress(FetchError):
        fetch(public_site.url)
    assert public_site.requests


def test_a_bad_redirect_is_a_400_with_a_reason(public_site):
    redirect_to(public_site, b"mailto:a@example.com")
    response = post(public_site.url)
    assert response.status_code == 400
    assert f"{public_site.url} redirects to a URL that" in response.json()["detail"]


def test_a_reason_that_is_about_the_first_url_does_not_mention_a_redirect():
    with pytest.raises(BlockedURLError) as caught:
        fetch("ftp://example.com/")
    assert "redirect" not in str(caught.value)


@pytest.mark.parametrize(
    ("target", "landed_on"),
    [
        (b"/next", "/next"),
        (b"next", "/next"),
        (b"../../next", "/next"),
        (b"?page=2", "/?page=2"),
        (b"/caf\xc3\xa9", "/caf%C3%A9"),
        (b"/a b", "/a%20b"),
        (b"//site.example.com:PORT/next", "/next"),
        (b"http://SITE.example.com:PORT/next", "/next"),
    ],
)
def test_an_ordinary_redirect_is_followed(public_site, target, landed_on):
    redirect_to(public_site, target.replace(b"PORT", b"%d" % public_site.port))
    assert fetch(public_site.url).url == public_site.url.removesuffix("/") + landed_on


# --------------------------------------------------------------------------------------
# URLs nobody thought of
# --------------------------------------------------------------------------------------


def test_ten_thousand_mangled_urls_never_crash():
    # The seed is fixed, so it's the same 10,000 every time.
    rng = random.Random(54)
    pieces = [*"[]@:/?#%.\\ -_&|{}\t\n\x00", "http://", "https:", "xn--", "::1", "%00", "..", "127"]
    pieces += ["example.com", "ß", "☃", "‍", "‮", "１", HALF_A_CHARACTER, "a" * 70, "😀"]
    for _ in range(10_000):
        url = "http://" * (rng.random() < 0.8) + "".join(rng.choices(pieces, k=rng.randint(1, 7)))
        for read in (parse_url, cache_key):
            try:
                read(url)
            except BlockedURLError as exc:
                str(exc).encode()  # fails if the reason can't be sent
