"""Safe HTTP fetcher.

This module is the service's SSRF boundary. A user hands us an arbitrary URL and we open a
socket to it, so every request has to be proven to point at a public host *before* it is
made, and again after every redirect. See docs/decisions.md D10-D14 for the threat model
and the one gap that remains (DNS rebinding).
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from accessscan import USER_AGENT

TIMEOUT_SECONDS = 10.0
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
REQUIRED_MEDIA_TYPE = "text/html"

ALLOWED_SCHEMES = frozenset({"http", "https"})
ALLOWED_PORTS = frozenset({80, 443})
_DEFAULT_PORTS = {"http": 80, "https": 443}

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class FetchError(Exception):
    """A page could not be retrieved. Mapped to HTTP 400."""


class BlockedURLError(FetchError):
    """The URL is refused by policy and no request is made. Mapped to HTTP 400."""


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    """The final URL, after any redirects."""

    content_type: str
    html: str


def fetch(url: str) -> FetchResult:
    """Download `url` as HTML, or raise `BlockedURLError` / `FetchError`."""
    with httpx.Client(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        return _fetch_following_redirects(client, url)


def validate_url(url: str) -> list[IPAddress]:
    """Raise `BlockedURLError` unless `url` is safe to request.

    Returns the resolved addresses so a caller can reuse them without a second lookup.
    """
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise BlockedURLError(f"Could not parse that URL: {exc}") from exc

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        shown = repr(scheme) if scheme else "a URL with no scheme"
        raise BlockedURLError(f"Only http and https URLs can be scanned, not {shown}.")

    try:
        username, password, hostname, port = (
            parts.username,
            parts.password,
            parts.hostname,
            parts.port,
        )
    except ValueError as exc:
        raise BlockedURLError(f"That URL has a malformed host or port: {exc}") from exc

    if username or password:
        raise BlockedURLError("URLs containing a username or password cannot be scanned.")

    if not hostname:
        raise BlockedURLError("That URL has no host to scan.")

    effective_port = _DEFAULT_PORTS[scheme] if port is None else port
    if effective_port not in ALLOWED_PORTS:
        raise BlockedURLError(f"Only ports 80 and 443 can be scanned, not {effective_port}.")

    addresses = _resolve(hostname, effective_port)
    for address in addresses:
        if _is_internal(address):
            raise BlockedURLError(
                f"{hostname} resolves to {address}, which is not a public internet address."
            )
    return addresses


def _fetch_following_redirects(client: httpx.Client, url: str) -> FetchResult:
    current = url
    # One more attempt than MAX_REDIRECTS: N redirects need N+1 requests to reach a page.
    for _ in range(MAX_REDIRECTS + 1):
        validate_url(current)
        try:
            with client.stream("GET", current) as response:
                if httpx.codes.is_redirect(response.status_code):
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(
                            f"{current} returned a redirect with no Location header."
                        )
                    current = urljoin(current, location)
                    continue
                return _read_html(response, current)
        except httpx.HTTPError as exc:
            raise FetchError(f"Could not fetch {current}: {exc}") from exc

    raise FetchError(f"{url} redirected more than {MAX_REDIRECTS} times.")


def _read_html(response: httpx.Response, url: str) -> FetchResult:
    if not response.is_success:
        raise FetchError(f"{url} returned HTTP {response.status_code}.")

    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != REQUIRED_MEDIA_TYPE:
        served = repr(media_type) if media_type else "no content type"
        raise FetchError(f"Only {REQUIRED_MEDIA_TYPE} pages can be scanned; {url} served {served}.")

    # Content-Length is attacker-controlled, so the ceiling is enforced on bytes actually
    # read rather than on what the server claims it will send.
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise FetchError(
                f"{url} is too large to scan; the limit is {MAX_BODY_BYTES // 1024} KB."
            )
        chunks.append(chunk)

    return FetchResult(
        url=url,
        content_type=media_type,
        html=_decode(b"".join(chunks), response.charset_encoding),
    )


def _decode(body: bytes, charset: str | None) -> str:
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        # The server named a charset Python does not know.
        return body.decode("utf-8", errors="replace")


def _resolve(hostname: str, port: int) -> list[IPAddress]:
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"Could not resolve the host {hostname!r}.") from exc

    addresses = []
    for info in infos:
        try:
            # Strip any IPv6 scope suffix, e.g. "fe80::1%eth0".
            addresses.append(ipaddress.ip_address(str(info[4][0]).split("%")[0]))
        except ValueError:
            continue

    if not addresses:
        raise FetchError(f"The host {hostname!r} has no usable IP address.")
    return addresses


def _is_internal(address: IPAddress) -> bool:
    """True for any address that must not be reached from a user-supplied URL."""
    if isinstance(address, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(address)
        if embedded is not None:
            return _is_internal(embedded)

    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address tunnelled inside an IPv6 one, if there is one.

    Three encodings can smuggle 127.0.0.1 past an IPv6-only check: `::ffff:127.0.0.1`
    (mapped), `2002::/16` (6to4) and `2001::/32` (Teredo).
    """
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    if address.teredo is not None:
        return address.teredo[1]
    return None
