"""The same-URL scan cache (cache.py)."""

import pytest

from accessscan.cache import TTL_SECONDS, ScanCache, cache_key


def test_a_cached_id_is_returned_until_it_expires(clock):
    cache = ScanCache(clock=clock)
    assert cache.get("u") is None
    cache.put("u", "report-1")
    clock.advance(TTL_SECONDS - 1)
    assert cache.get("u") == "report-1"
    clock.advance(1)  # exactly ten minutes old
    assert cache.get("u") is None
    assert len(cache) == 0  # the expired entry was dropped, not just hidden


def test_putting_again_replaces_the_id_and_restarts_the_clock(clock):
    cache = ScanCache(clock=clock)
    cache.put("u", "report-1")
    clock.advance(TTL_SECONDS - 1)
    cache.put("u", "report-2")
    clock.advance(TTL_SECONDS - 1)
    assert cache.get("u") == "report-2"


def test_the_oldest_entry_goes_when_the_cache_is_full(clock):
    cache = ScanCache(max_entries=2, clock=clock)
    for n in range(3):
        cache.put(f"u{n}", f"report-{n}")
        clock.advance(1)
    assert cache.get("u0") is None
    assert cache.get("u1") == "report-1"
    assert cache.get("u2") == "report-2"


def test_expired_entries_are_cleared_out_as_new_ones_arrive(clock):
    cache = ScanCache(clock=clock)
    for n in range(5):
        cache.put(f"u{n}", f"report-{n}")
    clock.advance(TTL_SECONDS)
    cache.put("fresh", "report-new")
    assert len(cache) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("HTTPS://Example.COM/a", "https://example.com/a"),  # scheme and host ignore case
        ("https://example.com", "https://example.com/"),  # empty path is /
        ("https://example.com/a#section", "https://example.com/a"),  # fragment isn't sent
        ("  https://example.com/a  ", "https://example.com/a"),
    ],
)
def test_spellings_of_the_same_page_share_a_key(first, second):
    assert cache_key(first) == cache_key(second)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("https://example.com/A", "https://example.com/a"),  # paths may be case-sensitive
        ("https://example.com/?page=1", "https://example.com/?page=2"),
        ("http://example.com/", "https://example.com/"),
        ("https://example.com/", "https://www.example.com/"),
    ],
)
def test_different_pages_get_different_keys(first, second):
    assert cache_key(first) != cache_key(second)
