"""Safe-fetcher tests.

This is the SSRF boundary of the whole service, so these tests are written before the
implementation. Nothing here touches the network: every HTTP call is intercepted by respx
and every name lookup by the `dns` fixture, which fails closed on any host a test did not
explicitly register.
"""

from urllib.parse import urlsplit

import httpx
import pytest
import respx

from accessscan.fetcher import (
    MAX_BODY_BYTES,
    MAX_REDIRECTS,
    TIMEOUT_SECONDS,
    BlockedURLError,
    FetchError,
    fetch,
)

PUBLIC_IP = "93.184.216.34"
HTML = (
    b"<!doctype html><html lang='en'><head><title>Hi</title></head><body><p>Hello</p></body></html>"
)
HTML_HEADERS = {"content-type": "text/html; charset=utf-8"}

# The `dns` fixture lives in conftest.py.


# --------------------------------------------------------------------------------------
# Limits match the specification
# --------------------------------------------------------------------------------------


def test_limits_match_the_specification():
    assert TIMEOUT_SECONDS == 10.0
    assert MAX_BODY_BYTES == 2 * 1024 * 1024
    assert MAX_REDIRECTS == 5


# --------------------------------------------------------------------------------------
# Scheme, credentials and port are rejected before any lookup happens
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/pub/file",
        "file:///etc/passwd",
        "gopher://example.com/",
        "data:text/html,<p>hi</p>",
        "//example.com/no-scheme",
    ],
)
def test_blocks_schemes_other_than_http_and_https(dns, url):
    dns["example.com"] = [PUBLIC_IP]
    with pytest.raises(BlockedURLError):
        fetch(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://user:pass@example.com/",
        "https://user:pass@example.com/",
        "https://admin@example.com/",
    ],
)
def test_blocks_embedded_credentials(dns, url):
    # The host resolves publicly, so a block here can only come from the credentials.
    dns["example.com"] = [PUBLIC_IP]
    with pytest.raises(BlockedURLError):
        fetch(url)


@pytest.mark.parametrize("url", ["http://example.com:8080/", "https://example.com:22/"])
def test_blocks_ports_other_than_80_and_443(dns, url):
    dns["example.com"] = [PUBLIC_IP]
    with pytest.raises(BlockedURLError):
        fetch(url)


@pytest.mark.parametrize("url", ["http:///nohost", "https://", "not a url at all"])
def test_blocks_a_url_with_no_usable_host(dns, url):
    with pytest.raises(BlockedURLError):
        fetch(url)


# --------------------------------------------------------------------------------------
# Addresses that must never be reached — the required case list
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "resolves_to"),
    [
        ("http://localhost/", "127.0.0.1"),
        ("http://127.0.0.1/", None),
        ("http://10.0.0.5/", None),
        ("http://192.168.1.1/", None),
        ("http://169.254.169.254/latest/meta-data/", None),
        ("http://[::1]/", None),
        ("http://[::ffff:127.0.0.1]/", None),
        # Decimal form of 127.0.0.1. Python's ipaddress will not parse it, but the system
        # resolver accepts it, which is exactly why the check runs on resolution results.
        ("http://2130706433/", "127.0.0.1"),
        ("http://metadata.google.internal/", "169.254.169.254"),
        ("https://private.example.com/", "172.16.0.1"),
        ("https://unspecified.example.com/", "0.0.0.0"),
        ("https://multicast.example.com/", "224.0.0.1"),
        ("https://v6private.example.com/", "fd00::1"),
        ("https://v6linklocal.example.com/", "fe80::1"),
        # Not public, but Python doesn't count either as private: the range carriers and cloud
        # networks use internally (100.64.0.0/10), and IPv6's old "site-local" range.
        ("https://shared.example.com/", "100.64.0.1"),
        ("https://v6sitelocal.example.com/", "fec0::1"),
        # 6to4 (2002::/16) embeds 127.0.0.1 in the next 32 bits.
        ("https://sixtofour.example.com/", "2002:7f00:1::"),
        # Teredo (2001::/32) embeds the client IPv4 inverted in the last 32 bits;
        # ~0xf5fffffa == 10.0.0.5.
        ("https://teredo.example.com/", "2001:0:4136:e378:8000:63bf:f5ff:fffa"),
    ],
)
def test_blocks_internal_and_reserved_addresses(dns, url, resolves_to):
    if resolves_to is not None:
        dns[urlsplit(url).hostname] = [resolves_to]
    with pytest.raises(BlockedURLError):
        fetch(url)


def test_blocks_when_any_resolved_address_is_internal(dns):
    # Split-horizon DNS: one public answer is not enough if another answer is internal.
    dns["split.example.com"] = [PUBLIC_IP, "10.0.0.5"]
    with pytest.raises(BlockedURLError):
        fetch("https://split.example.com/")


def test_an_unresolvable_host_is_a_plain_fetch_error(dns):
    with pytest.raises(FetchError) as caught:
        fetch("https://nothing-here.example/")
    assert not isinstance(caught.value, BlockedURLError)


# --------------------------------------------------------------------------------------
# Successful fetches
# --------------------------------------------------------------------------------------


@respx.mock
def test_fetches_a_normal_public_page(dns):
    dns["example.com"] = [PUBLIC_IP]
    route = respx.get("https://example.com/").mock(
        return_value=httpx.Response(200, content=HTML, headers=HTML_HEADERS)
    )

    result = fetch("https://example.com/")

    assert result.url == "https://example.com/"
    assert result.content_type == "text/html"
    assert "<title>Hi</title>" in result.html
    assert route.called
    assert route.calls.last.request.headers["user-agent"] == "AccessScan/0.1"


@respx.mock
@pytest.mark.parametrize(
    "content_type",
    ["text/html", "text/html; charset=utf-8", "TEXT/HTML;charset=UTF-8", "text/html ; foo=bar"],
)
def test_accepts_html_content_type_spellings(dns, content_type):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(200, content=HTML, headers={"content-type": content_type})
    )
    assert fetch("https://example.com/").content_type == "text/html"


@respx.mock
@pytest.mark.parametrize("url", ["http://example.com:80/", "https://example.com:443/"])
def test_allows_explicit_default_ports(dns, url):
    dns["example.com"] = [PUBLIC_IP]
    respx.get(url).mock(return_value=httpx.Response(200, content=HTML, headers=HTML_HEADERS))
    assert "Hello" in fetch(url).html


@respx.mock
def test_decodes_the_body_using_the_declared_charset(dns):
    dns["example.com"] = [PUBLIC_IP]
    body = "<html><head><title>Café</title></head></html>".encode("iso-8859-1")
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(
            200, content=body, headers={"content-type": "text/html; charset=iso-8859-1"}
        )
    )
    assert "Café" in fetch("https://example.com/").html


# --------------------------------------------------------------------------------------
# Redirects are followed manually, re-validating every hop
# --------------------------------------------------------------------------------------


def _redirect_chain(length: int) -> None:
    """Routes /r0 -> /r1 -> ... -> /r{length}, with a 200 HTML page at the end."""
    for index in range(length):
        respx.get(f"https://example.com/r{index}").mock(
            return_value=httpx.Response(302, headers={"location": f"/r{index + 1}"})
        )
    respx.get(f"https://example.com/r{length}").mock(
        return_value=httpx.Response(200, content=HTML, headers=HTML_HEADERS)
    )


@respx.mock
def test_follows_exactly_five_redirects(dns):
    dns["example.com"] = [PUBLIC_IP]
    _redirect_chain(MAX_REDIRECTS)

    result = fetch("https://example.com/r0")

    assert result.url == "https://example.com/r5"
    assert "Hello" in result.html


@respx.mock
def test_rejects_six_redirects_in_a_row(dns):
    dns["example.com"] = [PUBLIC_IP]
    _redirect_chain(MAX_REDIRECTS + 1)

    with pytest.raises(FetchError) as caught:
        fetch("https://example.com/r0")
    assert "redirect" in str(caught.value).lower()


@respx.mock
def test_blocks_a_redirect_that_points_at_a_private_address(dns):
    dns["example.com"] = [PUBLIC_IP]
    dns["internal.example.com"] = ["10.0.0.5"]
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(302, headers={"location": "https://internal.example.com/"})
    )

    with pytest.raises(BlockedURLError):
        fetch("https://example.com/")


@respx.mock
def test_blocks_a_redirect_that_changes_scheme(dns):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(302, headers={"location": "file:///etc/passwd"})
    )
    with pytest.raises(BlockedURLError):
        fetch("https://example.com/")


@respx.mock
def test_rejects_a_redirect_with_no_location_header(dns):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/").mock(return_value=httpx.Response(302))
    with pytest.raises(FetchError):
        fetch("https://example.com/")


# --------------------------------------------------------------------------------------
# Response guards: size, content type, status, transport failures
# --------------------------------------------------------------------------------------


@respx.mock
def test_aborts_a_body_larger_than_two_megabytes(dns):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/big").mock(
        return_value=httpx.Response(200, content=b"x" * (3 * 1024 * 1024), headers=HTML_HEADERS)
    )

    with pytest.raises(FetchError) as caught:
        fetch("https://example.com/big")
    assert "too large" in str(caught.value).lower()


@respx.mock
def test_accepts_a_body_just_under_the_limit(dns):
    dns["example.com"] = [PUBLIC_IP]
    body = b"<html lang='en'><title>t</title>" + b"y" * (MAX_BODY_BYTES - 100) + b"</html>"
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(200, content=body, headers=HTML_HEADERS)
    )
    assert len(fetch("https://example.com/").html) <= MAX_BODY_BYTES


@respx.mock
@pytest.mark.parametrize(
    "content_type",
    ["application/pdf", "application/json", "text/plain", "image/png", ""],
)
def test_rejects_content_types_that_are_not_html(dns, content_type):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/doc").mock(
        return_value=httpx.Response(
            200, content=b"%PDF-1.7", headers={"content-type": content_type}
        )
    )

    with pytest.raises(FetchError) as caught:
        fetch("https://example.com/doc")
    assert "text/html" in str(caught.value)


@respx.mock
@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
def test_rejects_error_statuses(dns, status):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/").mock(
        return_value=httpx.Response(status, content=HTML, headers=HTML_HEADERS)
    )

    with pytest.raises(FetchError) as caught:
        fetch("https://example.com/")
    assert str(status) in str(caught.value)


@respx.mock
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("refused"),
        httpx.RemoteProtocolError("bad framing"),
    ],
)
def test_maps_transport_failures_to_fetch_error(dns, error):
    dns["example.com"] = [PUBLIC_IP]
    respx.get("https://example.com/").mock(side_effect=error)

    with pytest.raises(FetchError):
        fetch("https://example.com/")
