"""FastAPI application.

Route handlers are deliberately `def`, not `async def`: a scan is one network fetch
followed by a CPU-bound lxml parse, and FastAPI runs sync handlers in a threadpool so the
parse cannot stall the event loop. See docs/decisions.md D5.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import FastAPI

from accessscan import __version__
from accessscan.models import ScanReport, ScanRequest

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
    """Stub: returns an empty, perfect-score report.

    Replaced in M2/M3 once the safe fetcher and rule engine exist. It is here so the
    response contract the front end codes against is fixed and tested from M1.
    """
    return ScanReport(
        id=str(uuid.uuid4()),
        url=request.url,
        host=urlsplit(request.url).hostname or "",
        score=100,
        duration_ms=0,
        created_at=datetime.now(UTC),
        issues=[],
    )
