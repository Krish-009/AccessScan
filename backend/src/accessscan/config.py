"""Settings read from the environment once, at import.

An invalid value raises, so the app fails to start instead of running half-configured.
`DATABASE_URL` is read in db.py instead, because it has no default (D33).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

FRONTEND_ORIGINS_ENV = "FRONTEND_ORIGINS"
SCAN_RATE_LIMIT_ENV = "SCAN_RATE_LIMIT"
TRUSTED_PROXY_HOPS_ENV = "TRUSTED_PROXY_HOPS"

DEFAULT_FRONTEND_ORIGIN = "http://localhost:3000"  # the Next.js dev server
DEFAULT_SCAN_RATE_LIMIT = 10  # scans per client per minute (D36)


@dataclass(frozen=True)
class Settings:
    # Origins the browser may call the API from (D38).
    frontend_origins: tuple[str, ...] = (DEFAULT_FRONTEND_ORIGIN,)
    scan_rate_limit: int = DEFAULT_SCAN_RATE_LIMIT
    # How many reverse proxies in front of the app append to X-Forwarded-For. 0 means none,
    # so the header is ignored. Clients can forge it, and the limit must not be dodgeable (D36).
    trusted_proxy_hops: int = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        def value(name: str) -> str | None:
            return (env.get(name) or "").strip() or None  # unset and blank both mean default

        settings = cls()
        if origins := value(FRONTEND_ORIGINS_ENV):
            settings = replace(settings, frontend_origins=_origins(origins))
        if limit := value(SCAN_RATE_LIMIT_ENV):
            settings = replace(settings, scan_rate_limit=_int(SCAN_RATE_LIMIT_ENV, limit, 1))
        if hops := value(TRUSTED_PROXY_HOPS_ENV):
            settings = replace(settings, trusted_proxy_hops=_int(TRUSTED_PROXY_HOPS_ENV, hops, 0))
        return settings


def _int(name: str, raw: str, minimum: int) -> int:
    try:
        number = int(raw)
    except ValueError:
        number = None
    if number is None or number < minimum:
        raise ValueError(f"{name} must be a whole number of at least {minimum}, not {raw!r}.")
    return number


def _origins(raw: str) -> tuple[str, ...]:
    """Parse a comma-separated list of origins such as `https://app.example.com`.

    A browser's Origin header never ends in a slash, so a trailing one is dropped rather
    than leaving an origin that silently never matches. `*` is refused: the spec restricts
    CORS to the front end.
    """
    origins = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        parts = urlsplit(origin)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or "*" in origin
            or parts.username is not None
            or parts.path
            or parts.query
            or parts.fragment
        ):
            raise ValueError(
                f"{FRONTEND_ORIGINS_ENV}: {origin!r} is not an origin like https://app.example.com"
            )
        origins.append(origin)
    if not origins:
        raise ValueError(f"{FRONTEND_ORIGINS_ENV} lists no origins.")
    return tuple(origins)
