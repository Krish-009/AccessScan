"""The 10-minute same-URL scan cache, in process (D30, D37)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

TTL_SECONDS = 600.0
MAX_ENTRIES = 10_000


class ScanCache:
    """Maps a URL to the id of its latest report for `ttl` seconds.

    It holds ids, not reports. The report is already in the database, and one report can
    run to megabytes, so caching whole reports would put memory at the mercy of the pages
    scanned. A hit costs two indexed queries instead of a fetch and a parse.
    """

    def __init__(
        self,
        ttl: float = TTL_SECONDS,
        max_entries: int = MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl
        self._max_entries = max_entries
        self._clock = clock
        # Every entry lives for the same ttl, so insertion order is also expiry order:
        # the oldest entry is always first.
        self._entries: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        """The cached report id for `key`, or None if it is missing or expired."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, report_id = entry
            if expires_at <= now:
                del self._entries[key]
                return None
            return report_id

    def put(self, key: str, report_id: str) -> None:
        now = self._clock()
        with self._lock:
            self._entries.pop(key, None)  # re-insert at the back, with a fresh expiry
            self._entries[key] = (now + self._ttl, report_id)
            while self._entries and (
                len(self._entries) > self._max_entries
                or next(iter(self._entries.values()))[0] <= now
            ):
                self._entries.popitem(last=False)

    def __len__(self) -> int:
        return len(self._entries)


def cache_key(url: str) -> str:
    """One key for the spellings of a URL that fetch the same page.

    Scheme and host are case-insensitive, an empty path means `/`, and the fragment never
    reaches the server. The path and query are left alone, because servers may treat
    their case as significant.
    """
    parts = urlsplit(url.strip())
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, "")
    )
