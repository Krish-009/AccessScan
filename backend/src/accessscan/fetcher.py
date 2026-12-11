"""Safe HTTP fetcher.

This module is the service's SSRF boundary. A user hands us an arbitrary URL and we open a
socket to it, so every request has to be proven to point at a public host *before* it is
made, and again after every redirect. See docs/decisions.md D10-D14 for the threat model.

That proof is worth nothing if the connection then goes somewhere else. So a host name is
read and looked up in one place, `check_url`, and connections go only to the addresses it
checked. The HTTP library never looks a name up for itself. See D53.

A fetch also has one time limit for all of it, because a server that can make it last can tie
up a worker thread. See D51. And it has one size limit, for the page as it arrives and again
once it is unpacked, because a tiny compressed page can unpack to fill the memory. See D54.

A URL's query string can hold a secret, so it is sent to the site and nowhere else: errors show
`public_url`, and the HTTP library's log is off. See D55.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import ipaddress
import logging
import re
import socket
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import httpcore
import httpx

from accessscan import USER_AGENT
from accessscan.privacy import public_url, secrets_in

TIMEOUT_SECONDS = 10.0  # for the whole fetch: every lookup, redirect, header and byte
ADDRESS_SECONDS = 2.0  # to connect to an address, when the host has others left to try
MAX_BODY_BYTES = 2 * 1024 * 1024  # as it arrives, and again once it is unpacked
UNPACK_BYTES = 64 * 1024  # the most to unpack in one go
MAX_REDIRECTS = 5
REQUIRED_MEDIA_TYPE = "text/html"

ALLOWED_SCHEMES = frozenset({"http", "https"})
ALLOWED_PORTS = frozenset({80, 443})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_HOST_MAX_CHARS = 253
_HOST_LABEL = re.compile(r"[a-z0-9_-]{1,63}")  # one part of a host name, between the dots
_UNPACKABLE = frozenset({"gzip", "x-gzip", "deflate"})
# Python calls these charsets, but no browser does. The first takes minutes to read a 2 MB page,
# and the others can produce half of a two-part character, which can't be saved.
_NOT_CHARSETS = frozenset({"punycode", "utf-7", "unicode-escape", "raw-unicode-escape"})

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# Below this level, these log whole URLs: each one requested, and where each redirect goes.
for _library in ("httpx", "httpcore"):
    logging.getLogger(_library).setLevel(logging.WARNING)


class FetchError(Exception):
    """A page could not be retrieved. Mapped to HTTP 400."""


class BlockedURLError(FetchError):
    """The URL is refused by policy and no request is made. Mapped to HTTP 400."""


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    """The final URL, after any redirects, with its query string."""

    content_type: str
    html: str

    visited: tuple[str, ...] = ()
    """Every URL on the way there, from the one asked for to `url`."""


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
            # "identity" asks for the page uncompressed. A server may ignore that.
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            trust_env=False,  # no proxies: one would look the host up for itself
        ) as client:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                return await _fetch_following_redirects(client, network, url)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError(
            f"{public_url(url)} took longer than {TIMEOUT_SECONDS:g} seconds to load."
        ) from exc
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


def parse_url(url: str) -> httpx.URL:
    """Raise `BlockedURLError` unless `url` is a valid URL, of a kind that can be scanned.

    The URL is read by the HTTP library's own parser. A second parser could find a different
    host in it, and the host that was checked would not be the one that is connected to.
    """
    try:
        parsed = httpx.URL(url.strip())
        _ = parsed.host  # fails for some international names, as it would during the request
    except httpx.InvalidURL as exc:
        raise BlockedURLError(f"That URL is not valid: {_without_quotes(exc)}.") from exc
    except UnicodeError as exc:  # no explanation worth showing
        raise BlockedURLError("That URL is not valid: it contains invalid characters.") from exc

    if parsed.scheme not in ALLOWED_SCHEMES:
        shown = repr(parsed.scheme) if parsed.scheme else "a URL with no scheme"
        raise BlockedURLError(f"Only http and https URLs can be scanned, not {shown}.")

    if parsed.userinfo:
        raise BlockedURLError("URLs containing a username or password cannot be scanned.")

    host = _host(parsed)
    if not host:
        raise BlockedURLError("That URL has no host to scan.")
    if not _is_valid_host(host):
        raise BlockedURLError("That URL is not valid: no site can have a host name like that.")

    if _port(parsed) not in ALLOWED_PORTS:
        raise BlockedURLError(f"Only ports 80 and 443 can be scanned, not {_port(parsed)}.")
    return parsed


def check_url(url: str) -> CheckedURL:
    """Raise `BlockedURLError` unless `url` is safe to request."""
    parsed = parse_url(url)
    host, port = _host(parsed), _port(parsed)
    addresses = _resolve(host, port)
    for address in addresses:
        if _is_internal(address):
            raise BlockedURLError(
                f"{host} resolves to {address}, which is not a public internet address."
            )
    return CheckedURL(parsed, host, port, addresses)


def _without_quotes(error: Exception) -> str:
    """The HTTP library's error message, up to anything it quotes.

    That can be a query string, or the password in a URL such as `http://user:pa/ss@host`.
    """
    return re.split(r"""[:,]? b?['"]|: """, str(error), maxsplit=1)[0].removesuffix(".")


def _host(url: httpx.URL) -> str:
    return url.raw_host.decode("ascii")


def _port(url: httpx.URL) -> int:
    return _DEFAULT_PORTS[url.scheme] if url.port is None else url.port


def _is_valid_host(host: str) -> bool:
    """False for a host that can't exist, such as one with an empty or over-long part."""
    if ":" in host:  # an IPv6 address, which the HTTP library has already checked
        return "%" not in host  # "%eth0" would name a network card on this machine
    host = host.removesuffix(".")
    return len(host) <= _HOST_MAX_CHARS and all(
        _HOST_LABEL.fullmatch(label) for label in host.split(".")
    )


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
    current, redirected_by = url, None
    visited = [url]
    # One more attempt than MAX_REDIRECTS: N redirects need N+1 requests to reach a page.
    for _ in range(MAX_REDIRECTS + 1):
        try:
            # In a thread, because a DNS lookup blocks.
            checked = await loop.run_in_executor(None, check_url, current)
        except BlockedURLError as exc:
            if redirected_by is None:
                raise
            # Otherwise it would read as if the URL the user typed was the problem.
            raise BlockedURLError(
                f"{redirected_by} redirects to a URL that cannot be scanned. {exc}"
            ) from exc
        network.allow(checked)
        current = str(checked.url)
        visited.append(current)
        shown = public_url(current, secrets_in(visited))
        try:
            async with client.stream("GET", checked.url) as response:
                if httpx.codes.is_redirect(response.status_code):
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(f"{shown} returned a redirect with no Location header.")
                    redirected_by, current = shown, str(checked.url.join(location))
                    continue
                media_type, html = await _read_html(response, shown)
                return FetchResult(current, media_type, html, tuple(visited))
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as exc:
            reason = str(exc) or "the connection was lost."  # some carry no message
            if isinstance(exc, httpx.ProtocolError):  # it can quote what the server sent
                reason = f"{_without_quotes(exc)}."
            raise FetchError(f"Could not fetch {shown}: {reason}") from exc
        except (httpx.InvalidURL, UnicodeError) as exc:
            # The HTTP library reads a redirect's target too, and some make it fail.
            raise BlockedURLError(f"{shown} redirects to a URL that is not valid.") from exc
        except zlib.error as exc:
            raise FetchError(f"{shown} sent a compressed page that is damaged.") from exc

    raise FetchError(f"{public_url(url)} redirected more than {MAX_REDIRECTS} times.")


async def _read_html(response: httpx.Response, shown: str) -> tuple[str, str]:
    """The page's media type and HTML. `shown` is its URL, as error messages may show it."""
    if not response.is_success:
        raise FetchError(f"{shown} returned HTTP {response.status_code}.")

    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != REQUIRED_MEDIA_TYPE:
        served = repr(media_type) if media_type else "no content type"
        raise FetchError(
            f"Only {REQUIRED_MEDIA_TYPE} pages can be scanned; {shown} served {served}."
        )

    body = await _read_body(response, shown)
    return media_type, _decode(body, response.charset_encoding)


async def _read_body(response: httpx.Response, shown: str) -> bytearray:
    """The page, unpacked if need be, and at most `MAX_BODY_BYTES` of it.

    The HTTP library could do the unpacking, but it unpacks everything that has arrived in one
    go, and only then is there a size to check. 492 bytes became 200 MB like that. See D54.
    """
    unpacker = _unpacker(response, shown)
    body = bytearray()
    received = 0
    # Content-Length is attacker-controlled, so the ceiling is enforced on bytes actually
    # read rather than on what the server claims it will send.
    async for chunk in response.aiter_raw():
        received += len(chunk)
        for piece in [chunk] if unpacker is None else _unpack(unpacker, chunk):
            body += piece
            if max(received, len(body)) > MAX_BODY_BYTES:
                raise FetchError(
                    f"{shown} is too large to scan; the limit is {MAX_BODY_BYTES // 1024} KB."
                )
            await asyncio.sleep(0)  # a chance for the time limit to end this
        if unpacker is not None and unpacker.eof:
            break  # like a browser, ignore anything after the end of the compressed page

    if unpacker is not None and not unpacker.eof:
        raise FetchError(f"{shown} sent a compressed page that is incomplete.")
    return body


def _unpacker(response: httpx.Response, shown: str) -> zlib._Decompress | None:
    """What to unpack the page with, or None if it isn't compressed."""
    encodings = [
        encoding.lower()
        for encoding in response.headers.get_list("content-encoding", split_commas=True)
        if encoding.lower() not in {"", "identity"}  # "identity" means not compressed
    ]
    if not encodings:
        return None
    if len(encodings) > 1:
        raise FetchError(f"{shown} is compressed more than once, so it cannot be scanned.")
    if encodings[0] not in _UNPACKABLE:
        raise FetchError(
            f"{shown} is compressed as {encodings[0]!r}; only gzip and deflate can be unpacked."
        )
    return zlib.decompressobj(zlib.MAX_WBITS | 32)  # 32 recognises both formats


def _unpack(unpacker: zlib._Decompress, packed: bytes) -> Iterator[bytes]:
    """`packed`, unpacked, in pieces of at most `UNPACK_BYTES`."""
    while True:
        piece = unpacker.decompress(packed, UNPACK_BYTES)
        yield piece
        if len(piece) < UNPACK_BYTES:
            return
        packed = unpacker.unconsumed_tail  # may be empty with more still to come out


def _decode(body: bytes | bytearray, charset: str | None) -> str:
    # The errors are for a charset Python does not know, or cannot use.
    with contextlib.suppress(LookupError, ValueError):
        if charset and codecs.lookup(charset).name not in _NOT_CHARSETS:
            return body.decode(charset, errors="replace")
    return body.decode("utf-8", errors="replace")


def _resolve(hostname: str, port: int) -> list[IPAddress]:
    try:
        # As bytes, because Python would apply its own spelling rules to a str (D53).
        infos = socket.getaddrinfo(hostname.encode("ascii"), port, type=socket.SOCK_STREAM)
    except OSError as exc:  # usually its subclass gaierror, but not always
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
