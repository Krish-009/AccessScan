"""FastAPI application.

Route handlers are deliberately `def`, not `async def`: a scan is one network fetch
followed by a CPU-bound lxml parse, and FastAPI runs sync handlers in a threadpool so the
parse cannot stall the event loop. See docs/decisions.md D5.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException

from accessscan import __version__
from accessscan.fetcher import FetchError, fetch
from accessscan.models import ScanReport, ScanRequest
from accessscan.scanner import scan

app = FastAPI(
    title="AccessScan",
    version=__version__,
    summary="Scores a public web page against 12 WCAG rules.",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/scans")
def create_scan(request: ScanRequest) -> ScanReport:
    """Fetch a page and report the accessibility issues on it.

    `score` is hard-coded to 100 until the scoring model lands in M6; `issues` is real.
    """
    started = time.perf_counter()
    try:
        page = fetch(request.url)
    except FetchError as exc:
        # Both BlockedURLError and FetchError are the caller's problem, not ours: they gave
        # us a URL we will not or cannot fetch.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    issues = scan(page.html)
    duration_ms = int((time.perf_counter() - started) * 1000)

    return ScanReport(
        id=str(uuid.uuid4()),
        url=page.url,
        host=urlsplit(page.url).hostname or "",
        score=100,
        duration_ms=duration_ms,
        created_at=datetime.now(UTC),
        issues=issues,
    )
