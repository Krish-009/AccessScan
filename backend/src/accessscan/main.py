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

from fastapi import Depends, FastAPI, HTTPException, Path, Query
from sqlalchemy.orm import Session

from accessscan import __version__
from accessscan.db import HOST_MAX_CHARS, database_url, get_session
from accessscan.fetcher import FetchError, fetch
from accessscan.models import ScanReport, ScanRequest, SiteHistory
from accessscan.scanner import scan
from accessscan.scoring import compute_score
from accessscan.store import load_report, save_report, site_history

HISTORY_DEFAULT_LIMIT = 50
HISTORY_MAX_LIMIT = 200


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

SessionDep = Annotated[Session, Depends(get_session)]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/scans")
def create_scan(request: ScanRequest, session: SessionDep) -> ScanReport:
    """Fetch a page, then save and return its accessibility issues and 0–100 score."""
    started = time.perf_counter()
    try:
        page = fetch(request.url)
    except FetchError as exc:
        # Both BlockedURLError and FetchError are the caller's problem, not ours: they gave
        # us a URL we will not or cannot fetch.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    issues = scan(page.html)
    duration_ms = int((time.perf_counter() - started) * 1000)

    report = ScanReport(
        id=str(uuid.uuid4()),
        url=page.url,
        host=urlsplit(page.url).hostname or "",
        score=compute_score(issues),
        duration_ms=duration_ms,
        created_at=datetime.now(UTC),
        issues=issues,
    )
    # If the save fails, the request fails (500). Returning the report anyway would hand
    # out an id whose shareable link is a 404.
    save_report(session, report)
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
