"""The 2 MB limit covers the page once it is unpacked, however small it was to send (D54).

Mocked responses are unpacked by the mock itself, so these tests use a real server on this
machine. Where memory matters, the test measures it.
"""

import gzip
import tracemalloc
import zlib

import pytest

from accessscan import fetcher
from accessscan.fetcher import MAX_BODY_BYTES, UNPACK_BYTES, BlockedURLError, FetchError, fetch

MB = 1024 * 1024
BOMB_BYTES = 200 * MB
# What a fetch may hold at its busiest. The page itself is up to 2 MB, and growing it
# briefly takes a second copy.
MEMORY_LIMIT = 3 * MAX_BODY_BYTES

PAGE = b"<!doctype html><html lang='en'><title>Hi</title><p>Hello</p></html>"


def squeeze(pieces):
    """gzip `pieces` one at a time, so the test doesn't hold 200 MB either."""
    packer = zlib.compressobj(9, wbits=31)
    return b"".join(packer.compress(piece) for piece in pieces) + packer.flush()


@pytest.fixture(scope="module")
def bomb():
    """200 MB, as 200 KB of gzip."""
    return squeeze(bytes(MB) for _ in range(BOMB_BYTES // MB))


@pytest.fixture(scope="module")
def stacked_bomb(bomb):
    """The same 200 MB in about 500 bytes: the gzip, gzipped again."""
    return squeeze([bomb])


def serve(site, body, *encodings):
    """Reply to every request with `body`, and a Content-Encoding header for each encoding."""
    head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n" % len(body)
    for encoding in encodings:
        head += f"Content-Encoding: {encoding}\r\n".encode()
    reply = head + b"\r\n" + body  # built now, so it doesn't count as memory the fetch used
    site.reply = lambda connection, _request: connection.sendall(reply)


def raw_deflate(data):
    packer = zlib.compressobj(wbits=-15)
    return packer.compress(data) + packer.flush()


def refusal(site):
    """Fetch the site, which must fail. Returns the reason given and the most memory used."""
    tracemalloc.start()
    try:
        with pytest.raises(FetchError) as caught:
            fetch(site.url)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert not isinstance(caught.value, BlockedURLError)
    return str(caught.value), peak


# --------------------------------------------------------------------------------------
# The attack: a tiny response that unpacks to 200 MB
# --------------------------------------------------------------------------------------


def test_the_attack_is_as_small_and_as_large_as_it_claims(stacked_bomb):
    assert len(stacked_bomb) < 500
    unpacker, size = zlib.decompressobj(31), 0
    packed = gzip.decompress(stacked_bomb)
    while not unpacker.eof:
        size += len(unpacker.decompress(packed, MB))
        packed = unpacker.unconsumed_tail
    assert size == BOMB_BYTES


@pytest.mark.parametrize(
    "encodings",
    [["gzip, gzip"], ["gzip", "gzip"], ["gzip,x-gzip"], ["GZIP , GZip"], ["gzip, identity, gzip"]],
)
def test_500_bytes_that_unpack_to_200_mb(public_site, stacked_bomb, encodings):
    serve(public_site, stacked_bomb, *encodings)
    reason, peak = refusal(public_site)

    assert "compressed more than once" in reason
    assert peak < MEMORY_LIMIT


@pytest.mark.parametrize("encoding", ["gzip", "x-gzip", "deflate"])
def test_200_kb_that_unpacks_to_200_mb(public_site, bomb, encoding):
    serve(public_site, bomb, encoding)
    reason, peak = refusal(public_site)
    assert "too large" in reason
    assert peak < MEMORY_LIMIT


def test_three_layers_of_compression(public_site, stacked_bomb):
    serve(public_site, squeeze([stacked_bomb]), "gzip, gzip, gzip")
    reason, peak = refusal(public_site)
    assert "compressed more than once" in reason
    assert peak < MEMORY_LIMIT


def test_only_one_layer_is_ever_unpacked(public_site, stacked_bomb):
    # Two layers, but the header admits to one. The page is then the inner gzip data.
    serve(public_site, stacked_bomb, "gzip")
    tracemalloc.start()
    try:
        page = fetch(public_site.url).html
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(page) < 250_000
    assert peak < MEMORY_LIMIT


# --------------------------------------------------------------------------------------
# The limit is exact
# --------------------------------------------------------------------------------------


def test_a_page_that_unpacks_to_exactly_the_limit_is_fetched(public_site):
    serve(public_site, gzip.compress(b"x" * MAX_BODY_BYTES), "gzip")
    assert len(fetch(public_site.url).html) == MAX_BODY_BYTES


def test_a_page_that_unpacks_to_one_byte_more_is_not(public_site):
    serve(public_site, gzip.compress(b"x" * (MAX_BODY_BYTES + 1)), "gzip")
    reason, _ = refusal(public_site)
    assert "too large" in reason


@pytest.mark.parametrize("size", [MAX_BODY_BYTES, MAX_BODY_BYTES + 1])
def test_the_limit_is_the_same_for_a_page_that_is_not_compressed(public_site, size):
    serve(public_site, b"x" * size)
    if size == MAX_BODY_BYTES:
        assert len(fetch(public_site.url).html) == size
    else:
        assert "too large" in refusal(public_site)[0]


@pytest.mark.parametrize(
    "size",
    [0, 1, UNPACK_BYTES - 1, UNPACK_BYTES, UNPACK_BYTES + 1, 2 * UNPACK_BYTES, 500_000],
)
def test_unpacking_in_pieces_loses_nothing(public_site, size):
    # Text that changes as it goes, so a piece lost or repeated would show.
    page = b"".join(b"%d," % n for n in range(size))[:size]
    serve(public_site, gzip.compress(page), "gzip")
    assert fetch(public_site.url).html == page.decode()


@pytest.mark.parametrize("size", [UNPACK_BYTES, 10 * UNPACK_BYTES])
def test_unpacking_a_page_that_compresses_very_well_loses_nothing(public_site, size):
    # All of it arrives before the first piece is full.
    serve(public_site, gzip.compress(b"x" * size), "gzip")
    assert fetch(public_site.url).html == "x" * size


def test_a_full_piece_can_have_more_after_it_with_nothing_left_to_read():
    # Without its checksum, all of the data is read before the first piece is full.
    page = b"x" * (UNPACK_BYTES + 100)
    packed = gzip.compress(page)[:-8]
    assert b"".join(fetcher._unpack(zlib.decompressobj(31), packed)) == page


def test_compressed_data_that_never_unpacks_to_anything_has_a_limit_too(public_site):
    # Empty blocks, sent as fast as the fetcher will take them.
    start = zlib.compressobj(wbits=31).flush(zlib.Z_FULL_FLUSH)
    serve(public_site, start + b"\x00\x00\x00\xff\xff" * MB, "gzip")
    reason, peak = refusal(public_site)
    assert "too large" in reason
    assert peak < MEMORY_LIMIT


def test_data_after_the_end_of_a_compressed_page_is_ignored(public_site):
    # As in a browser. Left to zlib, it would pile up in memory.
    serve(public_site, gzip.compress(PAGE) + b"x" * (20 * MB), "gzip")
    tracemalloc.start()
    try:
        assert fetch(public_site.url).html == PAGE.decode()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < MEMORY_LIMIT


# --------------------------------------------------------------------------------------
# Which kinds of compression are accepted
# --------------------------------------------------------------------------------------


def test_the_page_is_asked_for_uncompressed(public_site):
    serve(public_site, PAGE)
    fetch(public_site.url)
    headers = public_site.requests[0].lower().split(b"\r\n")
    assert [line for line in headers if line.startswith(b"accept-encoding")] == [
        b"accept-encoding: identity"
    ]


@pytest.mark.parametrize(
    ("encodings", "body"),
    [
        pytest.param([], PAGE, id="none"),
        pytest.param(["identity"], PAGE, id="identity"),
        pytest.param([""], PAGE, id="empty"),
        pytest.param(["gzip"], gzip.compress(PAGE), id="gzip"),
        pytest.param(["GZip"], gzip.compress(PAGE), id="capitals"),
        pytest.param(["x-gzip"], gzip.compress(PAGE), id="x-gzip"),
        pytest.param(["deflate"], zlib.compress(PAGE), id="deflate"),
        pytest.param(["gzip, identity"], gzip.compress(PAGE), id="gzip-and-identity"),
    ],
)
def test_one_layer_of_compression_is_unpacked(public_site, encodings, body):
    serve(public_site, body, *encodings)
    assert fetch(public_site.url).html == PAGE.decode()


@pytest.mark.parametrize("encoding", ["br", "zstd", "compress", "dcb", "utf-8", "gzip;q=1", "x"])
def test_any_other_compression_is_refused_by_name(public_site, encoding):
    serve(public_site, PAGE, encoding)
    reason, _ = refusal(public_site)
    assert f"compressed as {encoding!r}" in reason


@pytest.mark.parametrize("encodings", [["gzip, br"], ["br, gzip"], ["deflate", "gzip"]])
def test_any_mix_of_compression_is_refused(public_site, encodings):
    serve(public_site, PAGE, *encodings)
    reason, _ = refusal(public_site)
    assert "compressed more than once" in reason


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(PAGE, id="not-compressed-at-all"),
        pytest.param(b"\x1f\x8b" + b"\xff" * 50, id="nonsense"),
        pytest.param(gzip.compress(PAGE)[:-8] + bytes(8), id="wrong-checksum"),
        pytest.param(raw_deflate(PAGE), id="no-header"),
    ],
)
def test_compressed_data_that_is_damaged_is_refused(public_site, body):
    serve(public_site, body, "gzip")
    reason, _ = refusal(public_site)
    assert "damaged" in reason


@pytest.mark.parametrize("keep", [0, 5, 40, -1])
def test_a_compressed_page_that_stops_short_is_refused(public_site, keep):
    # Scanning half a page would give a score that looks right and isn't.
    serve(public_site, gzip.compress(PAGE)[:keep], "gzip")
    reason, _ = refusal(public_site)
    assert "incomplete" in reason


def test_a_redirect_is_not_unpacked(public_site, stacked_bomb):
    head = b"HTTP/1.1 302 Found\r\nLocation: /next\r\nContent-Encoding: gzip, gzip\r\n"
    head += b"Content-Length: %d\r\n\r\n" % len(stacked_bomb)
    page = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n" % len(PAGE)

    def reply(connection, request):
        wanted = page + PAGE if b"GET /next" in request else head + stacked_bomb
        connection.sendall(wanted)

    public_site.reply = reply
    assert fetch(public_site.url).html == PAGE.decode()


# --------------------------------------------------------------------------------------
# The charset a server names is as untrusted as the rest of its reply
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "charset",
    ["idna", "undefined", "punycode", "UTF-7", "unicode_escape", "no-such-charset", "hex"],
)
def test_a_charset_that_cannot_be_used_falls_back_to_utf_8(charset):
    assert fetcher._decode("Café".encode(), charset) == "Café"


@pytest.mark.parametrize("charset", ["utf-7", "unicode_escape", "raw_unicode_escape"])
def test_no_charset_produces_half_a_character(charset):
    # Half of a two-part character can't be saved or sent, so the scan would be a 500.
    for body in (rb"<img src='\ud800'>", b"<img src='+2AA-'>"):
        fetcher._decode(body, charset).encode()


def test_a_charset_containing_a_null_character_falls_back_to_utf_8():
    assert fetcher._decode("Café".encode(), "\x00") == "Café"
