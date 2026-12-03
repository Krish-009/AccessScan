"""Per-client rate limiting, in process (D30, D36)."""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import deque
from collections.abc import Callable

# Anything that is not an IP address is still a stable key. Cap it so a forged header
# cannot make one key arbitrarily large.
_MAX_KEY_CHARS = 64


class RateLimiter:
    """At most `limit` hits per key in any `window`-second span: a sliding-window log.

    Each key keeps the times of its recent allowed hits, so it never holds more than
    `limit` timestamps. A refused hit is not recorded: hammering doesn't extend a
    lockout, and memory doesn't grow. Keys idle for a whole window are swept once per
    window, so memory tracks the clients active in the last minute or two.
    """

    def __init__(
        self, limit: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()  # sync handlers run on many threads at once
        self._next_sweep = clock() + window

    def hit(self, key: str) -> int | None:
        """Record one hit for `key`. Returns None if it is allowed. Otherwise it returns
        the whole seconds until the next hit will be allowed (at least 1)."""
        now = self._clock()
        with self._lock:
            if now >= self._next_sweep:
                self._sweep(now)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(1, math.ceil(hits[0] + self._window - now))
            hits.append(now)
            return None

    def __len__(self) -> int:
        """How many clients are being tracked."""
        return len(self._hits)

    def _sweep(self, now: float) -> None:
        cutoff = now - self._window
        self._hits = {key: hits for key, hits in self._hits.items() if hits and hits[-1] > cutoff}
        self._next_sweep = now + self._window


def client_key(peer: str | None, forwarded_for: str | None, trusted_hops: int) -> str:
    """The identity a request is rate-limited under.

    With no trusted proxies, the TCP peer is the client and X-Forwarded-For is ignored,
    because anyone can send that header. With N trusted proxies, each one appends the
    address it received the request from. So the Nth entry from the right was written by our
    outermost proxy and names the real client. Everything to its left came from the client
    and may be forged. If there are fewer entries than proxies, the request did not come
    through them, so the peer is used.
    """
    address = peer or ""
    if trusted_hops and forwarded_for:
        entries = [entry.strip() for entry in forwarded_for.split(",")]
        if len(entries) >= trusted_hops:
            address = entries[-trusted_hops]
    return _bucket(address)


def _bucket(address: str) -> str:
    """Group addresses one client controls: an IPv6 client usually owns a whole /64, so
    limiting single IPv6 addresses would be trivial to dodge."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:_MAX_KEY_CHARS] or "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)
