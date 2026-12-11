"""The time limit covers the whole fetch, however the server spreads out the delay.

Mocked responses arrive all at once, so these tests use a real server on this machine. The
`slow_site` fixture is one that counts as public. Each slow server takes about
3 seconds unless the fetcher gives up first, and the limit is cut to half a second.
"""

import contextlib
import socket
import struct
import sys
import threading
import time
import zlib

import pytest

from accessscan import fetcher
from accessscan.fetcher import BlockedURLError, FetchError, fetch

LIMIT = 0.5
# Well over LIMIT, so a busy machine can't fail the test, and well under what the slow
# servers take, so a limit that restarts part-way can't pass it.
GAVE_UP_WITHIN = 1.5
DRIPS = 30
DRIP_PAUSE = 0.1

PAGE = b"<!doctype html><html lang='en'><title>Hi</title><p>Hello</p></html>"
OK = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
EMPTY_BLOCK = b"\x00\x00\x00\xff\xff"  # of compressed data, with more to follow
REDIRECT = b"HTTP/1.1 302 Found\r\nLocation: /next\r\nConnection: close\r\n\r\n"


def drip(connection, piece):
    """Send `piece` over and over, with a pause before each, for about 3 seconds."""
    with contextlib.suppress(OSError):  # raised when the fetcher hangs up
        for _ in range(DRIPS):
            time.sleep(DRIP_PAUSE)
            connection.sendall(piece)


@pytest.fixture
def slow_site(monkeypatch, public_site):
    monkeypatch.setattr(fetcher, "TIMEOUT_SECONDS", LIMIT)
    return public_site


def url_of(site, scheme="http"):
    return site.url.replace("http", scheme, 1)


def assert_gives_up_in_time(url):
    started = time.monotonic()
    with pytest.raises(FetchError) as caught:
        fetch(url)
    elapsed = time.monotonic() - started

    assert elapsed < GAVE_UP_WITHIN
    assert not isinstance(caught.value, BlockedURLError)
    assert "longer than 0.5 seconds" in str(caught.value)


# --------------------------------------------------------------------------------------
# A slow server
# --------------------------------------------------------------------------------------


def test_gives_up_on_a_body_that_drips(slow_site):
    def reply(connection, _request):
        connection.sendall(OK + b"Content-Length: 5000\r\n\r\n")
        drip(connection, b"x")

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))


def test_gives_up_on_headers_that_drip(slow_site):
    # The fetcher has no response object yet, so nothing that checks the clock between
    # chunks of the body would ever run.
    def reply(connection, _request):
        connection.sendall(OK)
        drip(connection, b"X-Wait: more\r\n")

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))


def test_gives_up_on_a_single_header_that_drips(slow_site):
    def reply(connection, _request):
        connection.sendall(OK + b"X-Wait: ")
        drip(connection, b"x")

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))


def test_gives_up_on_interim_responses_that_never_end(slow_site):
    # Any number of "100 Continue" responses may come before the real one.
    slow_site.reply = lambda connection, _: drip(connection, b"HTTP/1.1 100 Continue\r\n\r\n")
    assert_gives_up_in_time(url_of(slow_site))


def test_gives_up_on_a_compressed_body_that_never_produces_a_page(slow_site):
    # Empty blocks unpack to nothing, so the size limit never comes into it.
    packer = zlib.compressobj(wbits=31)
    start = packer.flush(zlib.Z_FULL_FLUSH)

    def reply(connection, _request):
        connection.sendall(OK + b"Content-Encoding: gzip\r\n\r\n" + start)
        drip(connection, EMPTY_BLOCK)

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))


def test_unpacking_counts_towards_the_limit(slow_site, monkeypatch):
    # The whole page arrives at once, but unpacks in 32 pieces that take 0.1 s each.
    real_unpack = fetcher._unpack

    def slow_unpack(*args):
        for piece in real_unpack(*args):
            time.sleep(DRIP_PAUSE)
            yield piece

    monkeypatch.setattr(fetcher, "_unpack", slow_unpack)
    body = zlib.compress(b" " * fetcher.MAX_BODY_BYTES)
    head = OK + b"Content-Encoding: deflate\r\nContent-Length: %d\r\n\r\n" % len(body)
    slow_site.reply = lambda connection, _: connection.sendall(head + body)
    assert_gives_up_in_time(url_of(slow_site))


def test_a_charset_that_takes_minutes_to_read_is_not_used(slow_site, monkeypatch):
    # Python calls "punycode" a charset. It took over 4 minutes on a page of 2 MB, and the
    # time limit can't interrupt it.
    monkeypatch.setattr(fetcher, "TIMEOUT_SECONDS", 10)
    body = b"b" * 500_000  # enough to take well over 10 seconds
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=PunyCode\r\n"
    head += b"Content-Length: %d\r\n\r\n" % len(body)
    slow_site.reply = lambda connection, _: connection.sendall(head + body)

    started = time.monotonic()
    assert fetch(url_of(slow_site)).html == body.decode()
    assert time.monotonic() - started < 5


def test_gives_up_on_a_server_that_never_answers(slow_site):
    slow_site.reply = lambda connection, _: time.sleep(3)
    assert_gives_up_in_time(url_of(slow_site))


def test_gives_up_on_a_tls_handshake_that_never_finishes(slow_site):
    slow_site.reply = lambda connection, _: time.sleep(3)
    assert_gives_up_in_time(url_of(slow_site, scheme="https"))


# --------------------------------------------------------------------------------------
# Slow redirects: each hop is quick enough, but together they aren't
# --------------------------------------------------------------------------------------


def test_redirects_share_one_limit(slow_site):
    def reply(connection, _request):
        time.sleep(LIMIT * 0.8)
        connection.sendall(REDIRECT)

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))
    assert len(slow_site.requests) == 2  # the limit ran out during the second hop


def test_gives_up_on_a_redirect_whose_headers_drip(slow_site):
    def reply(connection, _request):
        connection.sendall(b"HTTP/1.1 302 Found\r\nLocation: /next\r\n")
        drip(connection, b"X-Wait: more\r\n")

    slow_site.reply = reply
    assert_gives_up_in_time(url_of(slow_site))
    assert len(slow_site.requests) == 1


# --------------------------------------------------------------------------------------
# Slow DNS: a site's owner also runs its name server
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "slow_lookup", [pytest.param(1, id="first-page"), pytest.param(2, id="redirect")]
)
def test_gives_up_on_a_slow_dns_lookup(slow_site, monkeypatch, slow_lookup):
    answer = socket.getaddrinfo  # the `dns` fixture's
    lookups = []
    finish = threading.Event()

    def slow_getaddrinfo(*args, **kwargs):
        lookups.append(args)
        if len(lookups) == slow_lookup:
            finish.wait(3)
        return answer(*args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", slow_getaddrinfo)
    slow_site.reply = lambda connection, _: connection.sendall(REDIRECT)
    try:
        assert_gives_up_in_time(url_of(slow_site))
    finally:
        finish.set()
    assert len(lookups) == slow_lookup


# --------------------------------------------------------------------------------------
# What giving up must not break
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_giving_up_closes_the_connection(slow_site, scheme):
    slow_site.reply = lambda connection, _: None
    assert_gives_up_in_time(url_of(slow_site, scheme=scheme))
    assert slow_site.dropped.wait(2)


def test_a_slow_page_that_finishes_in_time_is_fetched(slow_site, monkeypatch):
    monkeypatch.setattr(fetcher, "TIMEOUT_SECONDS", 10)

    def reply(connection, _request):
        connection.sendall(OK + b"Content-Length: %d\r\n\r\n" % len(PAGE))
        for byte in PAGE:
            time.sleep(0.01)
            connection.sendall(bytes([byte]))

    slow_site.reply = reply
    assert "Hello" in fetch(url_of(slow_site)).html


def test_a_connection_cut_off_part_way_says_so(slow_site):
    # The HTTP library reports some of these with no message at all.
    def reply(connection, _request):
        connection.sendall(OK + b"Content-Length: 5000\r\n\r\n<p>")
        # A linger time of 0 makes close() reset the connection instead of ending it.
        linger = struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        connection.close()

    slow_site.reply = reply
    with pytest.raises(FetchError) as caught:
        fetch(url_of(slow_site))
    assert not str(caught.value).rstrip().endswith(":")
