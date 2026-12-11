"""FastAPI application.

Route handlers are deliberately `def`, not `async def`: a scan is one network fetch
followed by a CPU-bound lxml parse, and FastAPI runs sync handlers in a threadpool so the
parse cannot stall the event loop. See docs/decisions.md D5. The database calls are
synchronous for the same reason.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from accessscan import __version__
from accessscan.cache import ScanCache, cache_key
from accessscan.config import Settings
from accessscan.db import HOST_MAX_CHARS, database_url, get_session
from accessscan.fetcher import BlockedURLError, FetchError, fetch
from accessscan.models import ScanReport, ScanRequest, SiteHistory
from accessscan.privacy import has_query, public_url, secrets_in
from accessscan.ratelimit import RateLimiter, client_key
from accessscan.scanner import scan
from accessscan.scoring import compute_score
from accessscan.store import load_report, save_report, site_history

HISTORY_DEFAULT_LIMIT = 50
HISTORY_MAX_LIMIT = 200

# Read once, at import: a bad value stops the app before it serves anything.
settings = Settings.from_env()
_rate_limiter = RateLimiter(limit=settings.scan_rate_limit)
_scan_cache = ScanCache()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Refuse to start without a database (D33). If the check waited for the first scan, a
    # deploy that forgot DATABASE_URL would pass its health check and then fail every scan.
    database_url()
    yield


app = FastAPI(
    title="AccessScan",
    version=__version__,
    summary="Scores a public web page against 12 WCAG rules.",
    lifespan=lifespan,
)
# Only the front end may call the API from a browser (D38). The two exposed headers let it
# read when to retry after a 429, and whether a result came from the cache.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.frontend_origins),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    expose_headers=["Retry-After", "X-Cache"],
    max_age=600,
)


@app.exception_handler(FetchError)
def cannot_fetch(_request: Request, exc: FetchError) -> JSONResponse:
    """400, because the caller gave us a URL we will not or cannot fetch."""
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422, as FastAPI does it, but without repeating the input.

    The input may be something that can't be sent back, such as half of a two-part Unicode
    character, and FastAPI's own reply then fails with a 500 (D54).
    """
    if any(error["type"] == "string_unicode" for error in exc.errors()):
        # That half character, in a URL. A malformed URL is a 400, whatever is wrong with it.
        reason = "That URL is not valid: it contains invalid characters."
        return cannot_fetch(request, BlockedURLError(reason))
    detail = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


# Dependencies are functions, so tests can swap in fresh or clock-controlled instances.
def get_settings() -> Settings:
    return settings


def get_rate_limiter() -> RateLimiter:
    return _rate_limiter


def get_scan_cache() -> ScanCache:
    return _scan_cache


SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CacheDep = Annotated[ScanCache, Depends(get_scan_cache)]


def limit_scans(
    request: Request,
    config: SettingsDep,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> None:
    """429 once a client has started `scan_rate_limit` scans in the last minute (D36)."""
    # A proxy may add a second header line instead of extending the first; both count.
    forwarded_for = ",".join(request.headers.getlist("x-forwarded-for")) or None
    peer = request.client.host if request.client else None
    retry_after = limiter.hit(client_key(peer, forwarded_for, config.trusted_proxy_hops))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Too many scans. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/scans", dependencies=[Depends(limit_scans)])
def create_scan(
    request: ScanRequest, response: Response, session: SessionDep, cache: CacheDep
) -> ScanReport:
    """Fetch a page, then save and return its accessibility issues and 0–100 score.

    The report is public, so it leaves out the URL's query string (D55).

    A URL scanned in the last 10 minutes returns that report instead, same id and
    timestamp, with `X-Cache: HIT` (D37).
    """
    key = cache_key(request.url)
    cached_id = cache.get(key)
    if cached_id is not None:
        cached = load_report(session, uuid.UUID(cached_id))
        if cached is not None:
            response.headers["X-Cache"] = "HIT"
            return cached
    response.headers["X-Cache"] = "MISS"

    started = time.perf_counter()
    page = fetch(request.url)
    secrets = secrets_in(page.visited)
    issues = scan(page.html, secrets)
    duration_ms = int((time.perf_counter() - started) * 1000)

    report = ScanReport(
        id=str(uuid.uuid4()),
        url=public_url(page.url, secrets),
        query_hidden=has_query(request.url) or has_query(page.url),
        host=urlsplit(page.url).hostname or "",
        score=compute_score(issues),
        duration_ms=duration_ms,
        created_at=datetime.now(UTC),
        issues=issues,
    )
    # If the save fails, the request fails (500). Returning the report anyway would hand
    # out an id whose shareable link is a 404.
    save_report(session, report)
    cache.put(key, report.id)  # only after the save, so the cache never points at nothing
    return report


@app.get("/scans/{scan_id}")
def read_scan(scan_id: uuid.UUID, session: SessionDep) -> ScanReport:
    """A saved report: what a shareable report link shows."""
    report = load_report(session, scan_id)
    if report is None:
        raise HTTPException(status_code=404, detail="No report with that id.")
    return report


@app.get("/sites/{host}/history")
def read_site_history(
    host: Annotated[str, Path(max_length=HOST_MAX_CHARS)],
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=HISTORY_MAX_LIMIT)] = HISTORY_DEFAULT_LIMIT,
) -> SiteHistory:
    """A host's scores over time, newest first. Hosts are stored lower-case."""
    history = site_history(session, host.lower(), limit)
    if history is None:
        raise HTTPException(status_code=404, detail=f"No scans recorded for {host}.")
    return history
