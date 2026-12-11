"""Safe HTTP fetcher.

This module is the service's SSRF boundary. A user hands us an arbitrary URL and we open a
socket to it, so every request has to be proven to point at a public host *before* it is
made, and again after every redirect. See docs/decisions.md D10-D14 for the threat model.

That proof is worth nothing if the connection then goes somewhere else. So a host name is
read and looked up in one place, `check_url`, and connections go only to the addresses it
checked. The HTTP library never looks a name up for itself. See D53.

A fetch also has one time limit for all of it, because a server that can make it last can tie
up a worker thread. See D51.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urljoin

import httpcore
import httpx

from accessscan import USER_AGENT

TIMEOUT_SECONDS = 10.0  # for the whole fetch: every lookup, redirect, header and byte
ADDRESS_SECONDS = 2.0  # to connect to an address, when the host has others left to try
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
    # An event loop of its own, because a running fetch can then be cancelled at whatever it is
    # waiting for. Checking a clock between steps would miss the waits inside a step, such as
    # a server sending its headers a byte at a time.
    #
    # Not asyncio.run(): before returning, it waits for any DNS lookup that is still running in
    # a thread, and nothing can interrupt one. And the standard loop by name, so that a fetch
    # runs on the loop the tests use, and not on uvloop, which is installed on Linux.
    loop = asyncio.SelectorEventLoop()
    try:
        return loop.run_until_complete(_fetch_within_the_limit(url))
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


async def _fetch_within_the_limit(url: str) -> FetchResult:
    network = _CheckedNetwork()
    try:
        async with httpx.AsyncClient(
            transport=_CheckedTransport(network),
            timeout=TIMEOUT_SECONDS,  # httpx restarts this for every read, so it isn't the limit
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
            trust_env=False,  # no proxies: one would look the host up for itself
        ) as client:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                return await _fetch_following_redirects(client, network, url)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError(f"{url} took longer than {TIMEOUT_SECONDS:g} seconds to load.") from exc
    finally:
        # The client closes its connections, except one cancelled during its TLS handshake.
        await network.close()


@dataclass(frozen=True, slots=True)
class CheckedURL:
    """A URL that is safe to request, and the only addresses to request it from."""

    url: httpx.URL
    host: str
    """The name to look up and connect to. Lower-case ASCII, however it was typed."""

    port: int
    addresses: list[IPAddress]


def check_url(url: str) -> CheckedURL:
    """Raise `BlockedURLError` unless `url` is safe to request.

    The URL is read by the HTTP library's own parser. A second parser could find a different
    host in it, and the host that was checked would not be the one that is connected to.
    """
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise BlockedURLError(f"Could not parse that URL: {exc}") from exc

    if parsed.scheme not in ALLOWED_SCHEMES:
        shown = repr(parsed.scheme) if parsed.scheme else "a URL with no scheme"
        raise BlockedURLError(f"Only http and https URLs can be scanned, not {shown}.")

    if parsed.userinfo:
        raise BlockedURLError("URLs containing a username or password cannot be scanned.")

    host = parsed.raw_host.decode("ascii")
    if not host:
        raise BlockedURLError("That URL has no host to scan.")

    port = _DEFAULT_PORTS[parsed.scheme] if parsed.port is None else parsed.port
    if port not in ALLOWED_PORTS:
        raise BlockedURLError(f"Only ports 80 and 443 can be scanned, not {port}.")

    addresses = _resolve(host, port)
    for address in addresses:
        if _is_internal(address):
            raise BlockedURLError(
                f"{host} resolves to {address}, which is not a public internet address."
            )
    return CheckedURL(parsed, host, port, addresses)


class _CheckedNetwork(httpcore.AsyncNetworkBackend):
    """Opens the HTTP library's connections, and only to addresses that were checked.

    The library asks for a connection to a host by name. Looking the name up here could give a
    different answer from the one that was checked, so nothing here does: a host gets the
    addresses `allow` was given, and any other host gets no connection at all.
    """

    def __init__(self) -> None:
        self._sockets = httpcore.AnyIOBackend()
        self._addresses: dict[tuple[str, int], list[IPAddress]] = {}
        self._streams: list[httpcore.AsyncNetworkStream] = []

    def allow(self, checked: CheckedURL) -> None:
        """Allow connections for `checked`, and no longer for any URL before it."""
        self._addresses = {(checked.host, checked.port): checked.addresses}

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if (host, port) not in self._addresses:
            # Not a problem with the URL but a bug in this module, so not a FetchError.
            raise RuntimeError(f"Refused to connect to {host}:{port}, which was not checked.")

        *others, last = self._addresses[host, port]
        for address in others:
            with contextlib.suppress(httpcore.ConnectError, httpcore.ConnectTimeout):
                return await self._connect(address, port, ADDRESS_SECONDS)
        return await self._connect(last, port, timeout)

    async def _connect(
        self, address: IPAddress, port: int, timeout: float | None
    ) -> httpcore.AsyncNetworkStream:
        stream = await self._sockets.connect_tcp(str(address), port, timeout)
        self._streams.append(stream)
        return stream

    async def close(self) -> None:
        for stream in self._streams:
            await stream.aclose()


class _CheckedTransport(httpx.AsyncHTTPTransport):
    """httpx's usual transport, with connections opened by a `_CheckedNetwork`.

    Only where a connection goes is different. httpx still works with the host's name, so the
    Host header, the TLS certificate check and cookies are all for the name.
    """

    def __init__(self, network: _CheckedNetwork) -> None:
        tls = httpx.create_ssl_context(trust_env=False)
        super().__init__(verify=tls, trust_env=False)
        # httpx has no setting for this. Reading `_pool` before replacing it means that if httpx
        # ever renames it, every fetch fails, instead of the replacement quietly doing nothing.
        self._pool = type(self._pool)(ssl_context=tls, network_backend=network)


async def _fetch_following_redirects(
    client: httpx.AsyncClient, network: _CheckedNetwork, url: str
) -> FetchResult:
    loop = asyncio.get_running_loop()
    current = url
    # One more attempt than MAX_REDIRECTS: N redirects need N+1 requests to reach a page.
    for _ in range(MAX_REDIRECTS + 1):
        # In a thread, because a DNS lookup blocks.
        checked = await loop.run_in_executor(None, check_url, current)
        network.allow(checked)
        current = str(checked.url)
        try:
            async with client.stream("GET", checked.url) as response:
                if httpx.codes.is_redirect(response.status_code):
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(f"{current} returned a redirect with no Location header.")
                    current = urljoin(current, location)
                    continue
                return await _read_html(response, current)
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as exc:
            reason = str(exc) or "the connection was lost."  # some carry no message
            raise FetchError(f"Could not fetch {current}: {reason}") from exc

    raise FetchError(f"{url} redirected more than {MAX_REDIRECTS} times.")


async def _read_html(response: httpx.Response, url: str) -> FetchResult:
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
    async for chunk in response.aiter_bytes():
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
        # As bytes, because Python would apply its own spelling rules to a str (D53).
        infos = socket.getaddrinfo(hostname.encode("ascii"), port, type=socket.SOCK_STREAM)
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
        if address.is_site_local:
            return True

    return (
        not address.is_global  # also covers 100.64.0.0/10, which `is_private` doesn't
        or address.is_private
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
