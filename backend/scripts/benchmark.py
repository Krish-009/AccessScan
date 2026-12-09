"""Scan latency benchmark: p50 and p95 of `POST /scans`, uncached and cached (D44).

It drives an API that is already running and times each request on the client, so a
figure covers the HTTP round trip, the page fetch, the scan and the database write.
Requests go one at a time: this measures how long one person waits, not throughput.

- Uncached: each request carries a unique `accessscan-bench` query parameter, so its cache
  key is new and the API fetches and scans the page afresh. Sites ignore a parameter they
  do not know, so the page scanned is the same one.
- Cached: each URL is scanned once, untimed, to fill the cache, then requested `--rounds`
  times. Every one of those must come back `X-Cache: HIT`.

A response whose X-Cache header is not the one its phase expects is counted and left out
of that phase's percentiles. A 429 stops the run, because a throttled run measures the
rate limit, not the scan: start the API with a `SCAN_RATE_LIMIT` above the number of
scans one minute of the run sends.

    python scripts/benchmark.py --api http://127.0.0.1:8000 --rounds 5
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

BUST_PARAM = "accessscan-bench"
UNCACHED, WARM, CACHED = "uncached", "warm", "cached"
EXPECTED_CACHE = {UNCACHED: "MISS", CACHED: "HIT"}

DEFAULT_API = "http://127.0.0.1:8000"
DEFAULT_URLS = Path(__file__).with_name("urls.txt")
DEFAULT_ROUNDS = 5
# Seconds before each request that makes the API fetch a page, so no site sees a burst.
# Cache hits never reach the site, so they go back to back.
DEFAULT_PAUSE = 1.0
# The fetcher may follow 5 redirects with a 10 s timeout on each (D10); this is a backstop.
REQUEST_TIMEOUT = 90.0


class BenchmarkError(Exception):
    """The run cannot give a meaningful result: the API is down, throttling, and so on."""


@dataclass(frozen=True)
class Sample:
    phase: str
    url: str  # as sent, nonce included
    status: int | None  # None: no response at all (timeout, connection refused)
    cache: str | None  # the X-Cache header
    latency_ms: float  # on the client: request sent to body read
    server_ms: int | None  # the report's duration_ms: fetch + scan, timed by the API
    score: int | None
    issues: int | None
    error: str | None = None


@dataclass(frozen=True)
class Summary:
    phase: str
    sent: int
    measured: int  # 200s with the X-Cache header the phase expects
    unexpected_cache: int
    failed: int
    p50_ms: float | None
    p95_ms: float | None
    min_ms: float | None
    max_ms: float | None
    # The API's own fetch + scan time. Only meaningful for misses: a hit returns the
    # duration of the scan it was cached from.
    server_p50_ms: float | None
    server_p95_ms: float | None


def load_urls(path: Path) -> list[str]:
    """One URL per line. Blank lines and lines starting with `#` are skipped."""
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    urls = [line for line in lines if line and not line.startswith("#")]
    if not urls:
        raise BenchmarkError(f"{path} lists no URLs.")
    return urls


def bust(url: str, nonce: str) -> str:
    """`url` plus a cache-busting query parameter. The fragment is dropped: it is never sent."""
    parts = urlsplit(url)
    param = f"{BUST_PARAM}={nonce}"
    query = f"{parts.query}&{param}" if parts.query else param
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", query, ""))


def percentile(values: Sequence[float], p: float) -> float:
    """The p-th percentile, interpolated linearly between the two closest ranks.

    This is numpy's default method and `statistics.quantiles(method="inclusive")`: the 0th
    percentile is the minimum and the 100th the maximum, and one value is its own p95.
    """
    if not values:
        raise ValueError("percentile of no values")
    if not 0 <= p <= 100:
        raise ValueError(f"p must be between 0 and 100, not {p}")
    ordered = sorted(values)
    rank = (len(ordered) - 1) * p / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def timed_scan(
    client: httpx.Client, url: str, phase: str, clock: Callable[[], float] = time.perf_counter
) -> Sample:
    """Send one scan request and time it. A failure becomes a Sample, not an exception."""
    started = clock()
    try:
        response = client.post("/scans", json={"url": url})
    except httpx.HTTPError as exc:
        elapsed = (clock() - started) * 1000
        return Sample(phase, url, None, None, elapsed, None, None, None, _describe(exc))
    latency_ms = (clock() - started) * 1000
    cache = response.headers.get("x-cache")
    if response.status_code != 200:
        error = _detail(response)
        return Sample(phase, url, response.status_code, cache, latency_ms, None, None, None, error)
    report = response.json()
    return Sample(
        phase,
        url,
        200,
        cache,
        latency_ms,
        report["duration_ms"],
        report["score"],
        len(report["issues"]),
    )


def run(
    client: httpx.Client,
    urls: Sequence[str],
    rounds: int,
    *,
    pause: float = DEFAULT_PAUSE,
    clock: Callable[[], float] = time.perf_counter,
    sleep: Callable[[float], None] = time.sleep,
    run_id: str | None = None,
    progress: Callable[[int, int, Sample], None] | None = None,
) -> list[Sample]:
    """All uncached scans, then one warm-up scan per URL, then all cached scans.

    Rounds are the outer loop, so requests to any one site are spread across the run.
    `run_id` goes into every nonce, so a second run inside 10 minutes still misses.
    """
    run_id = run_id or uuid.uuid4().hex[:8]
    plan = [
        (UNCACHED, bust(url, f"{run_id}-{r}-{i}"))
        for r in range(rounds)
        for i, url in enumerate(urls)
    ]
    plan += [(WARM, url) for url in urls]
    plan += [(CACHED, url) for _ in range(rounds) for url in urls]

    samples: list[Sample] = []
    for n, (phase, url) in enumerate(plan, start=1):
        if n > 1 and phase != CACHED:
            sleep(pause)
        sample = timed_scan(client, url, phase, clock)
        if sample.status == 429:
            raise BenchmarkError(
                f"The API answered 429 after {n - 1} scans: {sample.error} Restart it with "
                f"SCAN_RATE_LIMIT above {len(plan)} so the limit cannot shape the numbers."
            )
        samples.append(sample)
        if progress is not None:
            progress(n, len(plan), sample)
    return samples


def summarise(samples: Sequence[Sample], phase: str) -> Summary:
    """Percentiles over the phase's samples that succeeded with the expected X-Cache."""
    mine = [s for s in samples if s.phase == phase]
    failed = [s for s in mine if s.status != 200]
    ok = [s for s in mine if s.status == 200]
    expected = EXPECTED_CACHE.get(phase)
    measured = [s for s in ok if expected is None or s.cache == expected]
    latencies = [s.latency_ms for s in measured]
    server = [float(s.server_ms) for s in measured if s.server_ms is not None]
    server_counts = phase != CACHED and bool(server)
    return Summary(
        phase=phase,
        sent=len(mine),
        measured=len(measured),
        unexpected_cache=len(ok) - len(measured),
        failed=len(failed),
        p50_ms=percentile(latencies, 50) if latencies else None,
        p95_ms=percentile(latencies, 95) if latencies else None,
        min_ms=min(latencies) if latencies else None,
        max_ms=max(latencies) if latencies else None,
        server_p50_ms=percentile(server, 50) if server_counts else None,
        server_p95_ms=percentile(server, 95) if server_counts else None,
    )


def markdown_rows(summaries: Sequence[Summary], date: str, url_count: int, rounds: int) -> str:
    """Rows for the latency table in docs/metrics.md."""
    rows = []
    for s in summaries:
        if s.p50_ms is None or s.p95_ms is None:
            continue
        notes = [f"{url_count} URLs × {rounds} rounds"]
        if s.server_p50_ms is not None and s.server_p95_ms is not None:
            notes.append(
                f"API fetch + scan p50 {s.server_p50_ms:.0f} / p95 {s.server_p95_ms:.0f} ms"
            )
        if s.failed or s.unexpected_cache:
            notes.append(f"excluded: {s.failed} failed, {s.unexpected_cache} wrong X-Cache")
        cached = "yes" if s.phase == CACHED else "no"
        rows.append(
            f"| {date} | {s.measured} | {cached} | {s.p50_ms:.0f} | {s.p95_ms:.0f} "
            f"| {'; '.join(notes)} |"
        )
    return "\n".join(rows)


def machine() -> dict[str, object]:
    """Where the client ran. The numbers are only comparable on the same setup."""
    return {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
    }


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default=DEFAULT_API, help=f"API base URL ({DEFAULT_API})")
    parser.add_argument("--urls", type=Path, default=DEFAULT_URLS, help="one URL per line")
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS, help="requests per URL")
    parser.add_argument(
        "--pause", type=float, default=DEFAULT_PAUSE, help="seconds before each page fetch"
    )
    parser.add_argument("--out", type=Path, default=Path("bench-results"), help="JSON folder")
    args = parser.parse_args(argv)
    if args.rounds < 1:
        parser.error("--rounds must be at least 1")

    try:
        urls = load_urls(args.urls)
        with httpx.Client(
            base_url=args.api, timeout=REQUEST_TIMEOUT, transport=transport
        ) as client:
            _check_health(client)
            started_at = datetime.now(UTC)
            samples = run(client, urls, args.rounds, pause=args.pause, sleep=sleep, progress=_show)
            finished_at = datetime.now(UTC)
    except BenchmarkError as exc:
        print(f"benchmark: {exc}", file=sys.stderr)
        return 1

    summaries = [summarise(samples, phase) for phase in (UNCACHED, CACHED)]
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"benchmark-{started_at:%Y%m%dT%H%M%SZ}.json"
    record = {
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "api": args.api,
        "rounds": args.rounds,
        "pause_s": args.pause,
        "urls": urls,
        "machine": machine(),
        "summaries": [asdict(s) for s in summaries],
        "samples": [asdict(s) for s in samples],
    }
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")

    for s in summaries:
        print(
            f"{s.phase}: {s.measured}/{s.sent} measured, p50 {_ms(s.p50_ms)}, "
            f"p95 {_ms(s.p95_ms)} ({s.failed} failed, {s.unexpected_cache} wrong X-Cache)"
        )
    print(markdown_rows(summaries, f"{started_at:%Y-%m-%d}", len(urls), args.rounds))
    print(f"raw results: {out}")
    return 0


def _check_health(client: httpx.Client) -> None:
    try:
        response = client.get("/health")
    except httpx.HTTPError as exc:
        raise BenchmarkError(f"API unreachable at {client.base_url}: {_describe(exc)}") from exc
    if response.status_code != 200:
        raise BenchmarkError(f"{client.base_url}health answered {response.status_code}.")


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return response.text[:200]
    return str(detail)[:200]


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def _ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f} ms"


def _show(n: int, total: int, s: Sample) -> None:
    outcome = s.error or f"score {s.score}, {s.issues} issues"
    print(
        f"[{n}/{total}] {s.phase:<8} {s.status or '---'} {s.cache or '----':<4} "
        f"{s.latency_ms:7.0f} ms  {s.url}  {outcome}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    sys.exit(main())
