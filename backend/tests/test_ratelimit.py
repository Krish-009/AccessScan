"""The sliding-window rate limiter and how clients are identified (ratelimit.py)."""

import threading

import pytest

from accessscan.ratelimit import RateLimiter, client_key

# --- RateLimiter ---------------------------------------------------------------------------


def test_allows_limit_hits_then_says_when_to_retry(clock):
    limiter = RateLimiter(limit=3, window=60, clock=clock)
    for _ in range(3):
        assert limiter.hit("a") is None
        clock.advance(10)
    # Hits at t=0, 10 and 20; now t=30. The first one leaves the window at t=60.
    assert limiter.hit("a") == 30


def test_the_window_slides_rather_than_resetting(clock):
    limiter = RateLimiter(limit=3, window=60, clock=clock)
    for _ in range(3):
        limiter.hit("a")
        clock.advance(10)
    clock.advance(30)  # t=60: only the t=0 hit has left the window
    assert limiter.hit("a") is None
    clock.advance(1)  # t=61: hits at 10, 20 and 60 are all still inside it
    assert limiter.hit("a") == 9


def test_refused_hits_do_not_extend_the_lockout(clock):
    limiter = RateLimiter(limit=1, window=60, clock=clock)
    limiter.hit("a")
    for _ in range(50):
        clock.advance(1)
        assert limiter.hit("a") is not None
    clock.advance(10)  # t=60, exactly one window after the only allowed hit
    assert limiter.hit("a") is None


def test_retry_after_is_never_zero(clock):
    limiter = RateLimiter(limit=1, window=60, clock=clock)
    limiter.hit("a")
    clock.advance(59.9)
    assert limiter.hit("a") == 1


def test_each_client_has_its_own_budget(clock):
    limiter = RateLimiter(limit=1, window=60, clock=clock)
    assert limiter.hit("a") is None
    assert limiter.hit("b") is None
    assert limiter.hit("a") is not None


def test_idle_clients_are_forgotten_after_a_window(clock):
    limiter = RateLimiter(limit=5, window=60, clock=clock)
    for n in range(100):
        limiter.hit(f"client-{n}")
    clock.advance(30)
    limiter.hit("recent")
    assert len(limiter) == 101

    clock.advance(31)  # the sweep is due; only "recent" hit within the last window
    limiter.hit("new")
    assert len(limiter) == 2


def test_concurrent_hits_never_exceed_the_limit():
    limiter = RateLimiter(limit=10, window=60)
    results = []
    start = threading.Barrier(50)

    def worker():
        start.wait()
        results.append(limiter.hit("a"))

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(None) == 10


# --- client_key ----------------------------------------------------------------------------


def test_without_trusted_proxies_a_forged_forwarded_for_is_ignored():
    assert client_key("203.0.113.5", "198.51.100.7", trusted_hops=0) == "203.0.113.5"


def test_one_trusted_proxy_means_the_rightmost_entry_is_the_client():
    # The left entry is what the client sent; the right one is what our proxy appended.
    forwarded = "6.6.6.6, 198.51.100.7"
    assert client_key("10.0.0.1", forwarded, trusted_hops=1) == "198.51.100.7"


def test_two_trusted_proxies_means_the_second_entry_from_the_right():
    forwarded = "6.6.6.6,198.51.100.7, 10.1.0.9"
    assert client_key("10.0.0.1", forwarded, trusted_hops=2) == "198.51.100.7"


@pytest.mark.parametrize("forwarded", [None, "", "198.51.100.7"])
def test_too_few_entries_for_the_proxies_falls_back_to_the_peer(forwarded):
    assert client_key("203.0.113.5", forwarded, trusted_hops=2) == "203.0.113.5"


def test_an_ipv6_client_is_limited_by_its_slash_64():
    one = client_key("2001:db8:1:2:aaaa::1", None, trusted_hops=0)
    other = client_key("2001:db8:1:2:bbbb::9", None, trusted_hops=0)
    assert one == other == "2001:db8:1:2::/64"
    assert client_key("2001:db8:1:3::1", None, trusted_hops=0) != one


def test_an_ipv4_mapped_address_is_the_ipv4_client():
    assert client_key("::ffff:203.0.113.5", None, trusted_hops=0) == "203.0.113.5"


def test_a_value_that_is_not_an_address_is_still_a_bounded_key():
    assert client_key("testclient", None, trusted_hops=0) == "testclient"
    assert len(client_key("x" * 500, None, trusted_hops=0)) == 64
    assert client_key(None, None, trusted_hops=0) == "unknown"
