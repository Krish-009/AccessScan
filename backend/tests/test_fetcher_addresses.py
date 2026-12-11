"""The fetcher connects only to the addresses it has checked (D53).

Checking an address protects nothing if the connection then goes somewhere else, so these
tests watch where connections really go. They run on a pretend internet (the `internet`
fixture) where every address check is the real one.
"""

import asyncio
import re
import ssl
import tomllib
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import httpcore
import pytest

from accessscan import fetcher
from accessscan.fetcher import BlockedURLError, FetchError, fetch

PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.215.14"
PRIVATE_IP = "127.0.0.1"

PUBLIC_PAGE = "The public site"
BACKEND = Path(__file__).parents[1]


def page(text):
    """A server's reply: an HTML page."""
    body = f"<!doctype html><html lang='en'><title>t</title><p>{text}</p></html>".encode()
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n" % len(body)
    return lambda connection, _request: connection.sendall(head + body)


def redirect(location):
    """A server's reply: a redirect."""
    head = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nConnection: close\r\n\r\n".encode()
    return lambda connection, _request: connection.sendall(head)


def changing(*answers):
    """A DNS answer that changes: each of `answers` in turn, and then the last one again."""
    remaining = list(answers)
    return lambda: remaining.pop(0) if len(remaining) > 1 else remaining[0]


@pytest.fixture
def internet(monkeypatch, dns, start_site):
    """A public site and a private service, both of them really on this machine.

    Public addresses lead to `site`. 127.0.0.1 leads to `private`, as it would for a service
    running next to the API. Nothing leaves the machine.
    """
    site, private = start_site(), start_site()
    site.reply = page(PUBLIC_PAGE)
    private.reply = page("PRIVATE")
    connections = []  # every address the fetcher tried, in order
    refusing, silent = set(), set()  # addresses that act dead
    real_connect = asyncio.SelectorEventLoop.sock_connect

    async def sock_connect(loop, sock, address):
        ip, port = address[:2]
        connections.append(ip)
        if ip in silent:
            await asyncio.sleep(30)
        if ip in (PUBLIC_IP, OTHER_PUBLIC_IP) and ip not in refusing:
            port = site.port
        elif ip != PRIVATE_IP:
            raise ConnectionRefusedError
        await real_connect(loop, sock, ("127.0.0.1", port))

    monkeypatch.setattr(asyncio.SelectorEventLoop, "sock_connect", sock_connect)
    monkeypatch.setattr(fetcher, "ALLOWED_PORTS", {private.port})

    def url(host, scheme="http"):
        return f"{scheme}://{host}:{private.port}/"

    return SimpleNamespace(
        site=site,
        private=private,
        port=private.port,
        connections=connections,
        refusing=refusing,
        silent=silent,
        url=url,
    )


# --------------------------------------------------------------------------------------
# One name, read two ways
# --------------------------------------------------------------------------------------


def test_the_sharp_s_exploit(internet, dns):
    # Python's DNS lookup reads "faß" as "fass". The HTTP library reads it as a different
    # name, so checking the first and connecting to the second reached 127.0.0.1.
    dns["fass.example.com"] = [PUBLIC_IP]
    dns["xn--fa-hia.example.com"] = [PRIVATE_IP]

    with pytest.raises(BlockedURLError):
        fetch(internet.url("faß.example.com"))
    assert internet.connections == []


# The characters that the two read differently, and what each makes of them.
TWO_READINGS = pytest.mark.parametrize(
    ("typed", "dns_reading", "http_reading"),
    [
        pytest.param("faß", "fass", "xn--fa-hia", id="sharp-s"),
        pytest.param("FAẞ", "fass", "xn--fa-hia", id="capital-sharp-s"),
        pytest.param("βόλος", "xn--nxasmq6b", "xn--nxasmm1c", id="final-sigma"),
        pytest.param(
            "نامه‌ای",
            "xn--mgba3gch31f",
            "xn--mgba3gch31f060k",
            id="zero-width-non-joiner",
        ),
        pytest.param(
            "ශ්‍රී",
            "xn--10cl1a0b",
            "xn--10cl1a0b660p",
            id="zero-width-joiner",
        ),
    ],
)


@TWO_READINGS
def test_a_name_read_two_ways_cannot_reach_a_private_address(
    internet, dns, typed, dns_reading, http_reading
):
    dns[f"{dns_reading}.example.com"] = [PUBLIC_IP]
    dns[f"{http_reading}.example.com"] = [PRIVATE_IP]

    with pytest.raises(BlockedURLError):
        fetch(internet.url(f"{typed}.example.com"))
    assert internet.connections == []


@TWO_READINGS
def test_a_name_read_two_ways_is_only_ever_read_one_way(
    internet, dns, typed, dns_reading, http_reading
):
    dns[f"{dns_reading}.example.com"] = [PRIVATE_IP]
    dns[f"{http_reading}.example.com"] = [PUBLIC_IP]

    result = fetch(internet.url(f"{typed}.example.com"))

    assert PUBLIC_PAGE in result.html
    assert dns.lookups == [f"{http_reading}.example.com"]
    assert internet.connections == [PUBLIC_IP]
    assert result.url == internet.url(f"{http_reading}.example.com")


def test_an_ordinary_unicode_name_is_fetched(internet, dns):
    dns["xn--bcher-kva.example.com"] = [PUBLIC_IP]
    assert PUBLIC_PAGE in fetch(internet.url("BÜCHER.example.com")).html
    assert dns.lookups == ["xn--bcher-kva.example.com"]


@pytest.mark.parametrize(
    "host",
    [
        pytest.param("１２７.0.0.1", id="fullwidth-digits"),
        pytest.param("①②⑦.⓪.⓪.①", id="circled-digits"),
        pytest.param("127․0․0․1", id="one-dot-leaders"),
        pytest.param("127。0。0。1", id="ideographic-full-stops"),
        pytest.param("ｌｏｃａｌｈｏｓｔ", id="fullwidth-letters"),
        pytest.param("local­host", id="soft-hyphen"),
        pytest.param("ſite.example.com", id="long-s"),
        pytest.param("☃.example.com", id="symbol"),
    ],
)
def test_a_disguised_name_is_refused(internet, dns, host):
    # Python's lookup turns every one of these into something plain, such as 127.0.0.1.
    dns["localhost"] = [PRIVATE_IP]
    with pytest.raises(BlockedURLError):
        fetch(internet.url(host))
    assert internet.connections == []


# --------------------------------------------------------------------------------------
# DNS that changes its answer (DNS rebinding)
# --------------------------------------------------------------------------------------


def test_dns_that_turns_private_after_the_check(internet, dns):
    dns["rebind.example.com"] = changing([PUBLIC_IP], [PRIVATE_IP])

    assert PUBLIC_PAGE in fetch(internet.url("rebind.example.com")).html
    assert dns.lookups == ["rebind.example.com"]  # once, and never again to connect
    assert internet.connections == [PUBLIC_IP]


def test_dns_that_turns_private_before_a_redirect_to_the_same_site(internet, dns):
    dns["rebind.example.com"] = changing([PUBLIC_IP], [PRIVATE_IP])
    internet.site.reply = redirect("/next")

    with pytest.raises(BlockedURLError):
        fetch(internet.url("rebind.example.com"))
    assert dns.lookups == ["rebind.example.com"] * 2
    assert internet.connections == [PUBLIC_IP]


@pytest.mark.parametrize(
    "answer",
    [[PRIVATE_IP, PUBLIC_IP], [PUBLIC_IP, PRIVATE_IP], [PUBLIC_IP, PRIVATE_IP, OTHER_PUBLIC_IP]],
)
def test_one_private_address_among_public_ones_blocks_them_all(internet, dns, answer):
    dns["mixed.example.com"] = answer
    with pytest.raises(BlockedURLError):
        fetch(internet.url("mixed.example.com"))
    assert internet.connections == []


# --------------------------------------------------------------------------------------
# IPv4 addresses written as IPv6 ones
# --------------------------------------------------------------------------------------

MAPPED = pytest.mark.parametrize(
    "address",
    [
        "::ffff:127.0.0.1",
        "::ffff:7f00:1",  # the same address, in hexadecimal
        "0:0:0:0:0:ffff:127.0.0.1",  # and again, in full
        "::ffff:10.0.0.5",
        "::ffff:172.16.0.1",
        "::ffff:192.168.1.1",
        "::ffff:169.254.169.254",
        "::ffff:100.64.0.1",
        "::ffff:0.0.0.0",
    ],
)


@MAPPED
def test_a_mapped_private_address_in_the_url_is_blocked(internet, address):
    with pytest.raises(BlockedURLError):
        fetch(internet.url(f"[{address}]"))
    assert internet.connections == []


@MAPPED
def test_a_mapped_private_address_from_dns_is_blocked(internet, dns, address):
    dns["mapped.example.com"] = [PUBLIC_IP, address]
    with pytest.raises(BlockedURLError):
        fetch(internet.url("mapped.example.com"))
    assert internet.connections == []


# --------------------------------------------------------------------------------------
# Redirects
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1:{port}/",
        "http://2130706433:{port}/",
        "http://[::1]:{port}/",
        "http://[::ffff:127.0.0.1]:{port}/",
        "http://localhost:{port}/",
        "http://private.example.com:{port}/",
        "//private.example.com:{port}/",
        "http://faß.example.com:{port}/",
    ],
)
def test_a_redirect_cannot_reach_a_private_address(internet, dns, target):
    dns.update(
        {
            "site.example.com": [PUBLIC_IP],
            "2130706433": [PRIVATE_IP],
            "localhost": [PRIVATE_IP],
            "private.example.com": [PRIVATE_IP],
            "fass.example.com": [PUBLIC_IP],
            "xn--fa-hia.example.com": [PRIVATE_IP],
        }
    )
    internet.site.reply = redirect(target.format(port=internet.port))

    with pytest.raises(BlockedURLError):
        fetch(internet.url("site.example.com"))
    assert internet.connections == [PUBLIC_IP]
    assert internet.private.requests == []


def test_a_redirect_to_a_disguised_name_is_refused(internet, dns):
    dns["site.example.com"] = [PUBLIC_IP]
    internet.site.reply = redirect(f"http://１２７.0.0.1:{internet.port}/")  # fullwidth digits
    with pytest.raises(FetchError):
        fetch(internet.url("site.example.com"))
    assert internet.connections == [PUBLIC_IP]


def test_each_redirect_is_looked_up_once_and_connects_there(internet, dns):
    # Every name turns private after its first lookup, so a second one would be noticed.
    dns["one.example.com"] = changing([PUBLIC_IP], [PRIVATE_IP])
    dns["two.example.com"] = changing([OTHER_PUBLIC_IP], [PRIVATE_IP])
    dns["three.example.com"] = changing([PUBLIC_IP], [PRIVATE_IP])
    replies = {
        b"one.example.com": redirect(internet.url("two.example.com")),
        b"two.example.com": redirect(internet.url("three.example.com")),
        b"three.example.com": page(PUBLIC_PAGE),
    }

    def reply(connection, request):
        host = re.search(rb"\r\nHost: ([^:\r]+)", request)[1]
        replies[host](connection, request)

    internet.site.reply = reply

    assert PUBLIC_PAGE in fetch(internet.url("one.example.com")).html
    assert dns.lookups == ["one.example.com", "two.example.com", "three.example.com"]
    assert internet.connections == [PUBLIC_IP, OTHER_PUBLIC_IP, PUBLIC_IP]


# --------------------------------------------------------------------------------------
# The site still sees its own name
# --------------------------------------------------------------------------------------


def test_the_host_header_is_the_name_and_not_the_address(internet, dns):
    dns["site.example.com"] = [PUBLIC_IP]
    fetch(internet.url("site.example.com"))
    assert f"\r\nHost: site.example.com:{internet.port}\r\n".encode() in internet.site.requests[0]


def test_the_certificate_is_checked_against_the_name_and_not_the_address(
    internet, dns, monkeypatch
):
    handshakes = []
    real_wrap_bio = ssl.SSLContext.wrap_bio

    def wrap_bio(context, *args, server_hostname=None, **kwargs):
        name = server_hostname.decode() if isinstance(server_hostname, bytes) else server_hostname
        handshakes.append((name, context.check_hostname, context.verify_mode))
        return real_wrap_bio(context, *args, server_hostname=server_hostname, **kwargs)

    monkeypatch.setattr(ssl.SSLContext, "wrap_bio", wrap_bio)
    dns["site.example.com"] = [PUBLIC_IP]

    with pytest.raises(FetchError):  # the test server doesn't speak TLS
        fetch(internet.url("site.example.com", scheme="https"))
    assert internet.connections == [PUBLIC_IP]
    assert handshakes == [("site.example.com", True, ssl.CERT_REQUIRED)]
    assert b"site.example.com" in internet.site.requests[0]  # the name the site was asked for


# --------------------------------------------------------------------------------------
# Nothing else chooses where a connection goes
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_proxy_settings_are_ignored(internet, dns, start_site, monkeypatch, scheme):
    # A proxy does its own DNS lookup, so going through one would undo the check.
    proxy = start_site()
    proxy.reply = page("PROXY")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.port}")
        monkeypatch.setenv(name.lower(), f"http://127.0.0.1:{proxy.port}")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    dns["site.example.com"] = [PUBLIC_IP]

    if scheme == "http":
        assert PUBLIC_PAGE in fetch(internet.url("site.example.com")).html
    else:
        with pytest.raises(FetchError):  # the test server doesn't speak TLS
            fetch(internet.url("site.example.com", scheme="https"))
    assert internet.connections == [PUBLIC_IP]
    assert proxy.requests == []


def test_a_host_that_was_not_checked_gets_no_connection(internet):
    network = fetcher._CheckedNetwork()
    with pytest.raises(RuntimeError):
        asyncio.run(network.connect_tcp("127.0.0.1", internet.port))
    assert internet.private.requests == []


# --------------------------------------------------------------------------------------
# The HTTP library really does use our connection code
#
# It has no public setting for that, so `_CheckedTransport` replaces a private attribute (D53).
# A new version of the library could stop using it, and pages would still load, unprotected.
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_every_connection_goes_through_our_code(internet, dns, monkeypatch, scheme):
    asked_for = []
    real_connect_tcp = fetcher._CheckedNetwork.connect_tcp

    async def connect_tcp(network, host, port, *args, **kwargs):
        asked_for.append((host, port))
        return await real_connect_tcp(network, host, port, *args, **kwargs)

    monkeypatch.setattr(fetcher._CheckedNetwork, "connect_tcp", connect_tcp)
    dns["one.example.com"], dns["two.example.com"] = [PUBLIC_IP], [OTHER_PUBLIC_IP]
    replies = [redirect(internet.url("two.example.com", scheme)), page(PUBLIC_PAGE)]
    internet.site.reply = lambda *args: replies.pop(0)(*args)

    if scheme == "http":
        assert PUBLIC_PAGE in fetch(internet.url("one.example.com")).html
    else:
        # The test server doesn't speak TLS, so each is a first request that fails.
        for host in ("one.example.com", "two.example.com"):
            with pytest.raises(FetchError):
                fetch(internet.url(host, scheme))
    assert asked_for == [("one.example.com", internet.port), ("two.example.com", internet.port)]
    assert internet.connections == [PUBLIC_IP, OTHER_PUBLIC_IP]


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_there_is_no_other_way_to_connect(internet, dns, monkeypatch, scheme):
    async def connect_tcp(*_args, **_kwargs):
        raise httpcore.ConnectError("our code refused")

    monkeypatch.setattr(fetcher._CheckedNetwork, "connect_tcp", connect_tcp)
    dns["site.example.com"] = [PUBLIC_IP]

    with pytest.raises(FetchError, match="our code refused"):
        fetch(internet.url("site.example.com", scheme))
    assert dns.lookups == ["site.example.com"]  # ours, and no second one to connect by name
    assert internet.connections == []


@pytest.mark.parametrize("library", ["httpx", "httpcore"])
def test_the_http_libraries_are_pinned(library):
    # So that a new version arrives only when someone chooses it, and these tests run on it.
    tested = f"{library}=={version(library)}"
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    locked = (BACKEND / "requirements.lock").read_text(encoding="utf-8").split()
    assert tested in project["project"]["dependencies"]
    assert tested in locked


# --------------------------------------------------------------------------------------
# A host with several addresses
# --------------------------------------------------------------------------------------


def test_the_next_address_is_tried_when_one_refuses(internet, dns):
    dns["site.example.com"] = [OTHER_PUBLIC_IP, PUBLIC_IP]
    internet.refusing.add(OTHER_PUBLIC_IP)
    assert PUBLIC_PAGE in fetch(internet.url("site.example.com")).html
    assert internet.connections == [OTHER_PUBLIC_IP, PUBLIC_IP]


def test_the_next_address_is_tried_when_one_never_answers(internet, dns, monkeypatch):
    monkeypatch.setattr(fetcher, "ADDRESS_SECONDS", 0.1, raising=False)
    dns["site.example.com"] = [OTHER_PUBLIC_IP, PUBLIC_IP]
    internet.silent.add(OTHER_PUBLIC_IP)
    assert PUBLIC_PAGE in fetch(internet.url("site.example.com")).html
    assert internet.connections == [OTHER_PUBLIC_IP, PUBLIC_IP]


def test_a_host_whose_addresses_all_refuse_is_a_fetch_error(internet, dns):
    dns["site.example.com"] = [OTHER_PUBLIC_IP, PUBLIC_IP]
    internet.refusing.update({OTHER_PUBLIC_IP, PUBLIC_IP})
    with pytest.raises(FetchError) as caught:
        fetch(internet.url("site.example.com"))
    assert not isinstance(caught.value, BlockedURLError)
