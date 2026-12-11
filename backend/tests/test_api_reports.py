"""Saved reports over HTTP: `POST /scans` saves the report, and `GET /scans/{id}` and
`GET /sites/{host}/history` read it back. The test database comes from conftest's
`_app_database`.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from accessscan.db import DATABASE_URL_ENV
from accessscan.fetcher import FetchError, FetchResult
from accessscan.main import HISTORY_MAX_LIMIT, app

client = TestClient(app)

# One critical issue (the image), so the saved report has an issue to round-trip.
PAGE = (
    "<!doctype html><html lang='en'><head><title>T</title></head>"
    "<body><h1>T</h1><img src='/a.png'></body></html>"
)


def _scan(monkeypatch, url="https://example.com/"):
    monkeypatch.setattr(
        "accessscan.main.fetch",
        lambda _requested: FetchResult(url=url, content_type="text/html", html=PAGE),
    )
    response = client.post("/scans", json={"url": url})
    assert response.status_code == 200
    return response.json()


# --- Shareable reports ---------------------------------------------------------------------


def test_a_reports_link_returns_exactly_what_the_scan_returned(monkeypatch):
    created = _scan(monkeypatch)
    assert created["issues"]  # the comparison below covers the issues too

    response = client.get(f"/scans/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_an_unknown_report_id_is_404():
    response = client.get(f"/scans/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["detail"] == "No report with that id."


def test_a_malformed_report_id_is_rejected():
    assert client.get("/scans/not-a-uuid").status_code == 422


def test_a_failed_fetch_saves_nothing(monkeypatch):
    def refuse(_requested):
        raise FetchError("https://example.com/ returned HTTP 404.")

    monkeypatch.setattr("accessscan.main.fetch", refuse)
    assert client.post("/scans", json={"url": "https://example.com/"}).status_code == 400
    assert client.get("/sites/example.com/history").status_code == 404


# --- Site history --------------------------------------------------------------------------


def test_history_lists_every_scan_of_the_host_and_no_other(monkeypatch):
    first = _scan(monkeypatch, "https://example.com/a")
    second = _scan(monkeypatch, "https://example.com/b")
    _scan(monkeypatch, "https://other.org/")

    response = client.get("/sites/example.com/history")
    assert response.status_code == 200
    body = response.json()
    assert body["host"] == "example.com"
    assert {entry["id"] for entry in body["scans"]} == {first["id"], second["id"]}
    # Newest first. Two quick scans can share a timestamp, so only check the order isn't
    # reversed; test_store.py checks the exact order with fixed times.
    times = [entry["created_at"] for entry in body["scans"]]
    assert times == sorted(times, reverse=True)

    entry = next(entry for entry in body["scans"] if entry["id"] == first["id"])
    assert entry == {
        key: first[key] for key in ("id", "url", "query_hidden", "score", "created_at")
    }


def test_history_matches_the_host_case_insensitively(monkeypatch):
    created = _scan(monkeypatch, "https://Example.COM/")
    assert created["host"] == "example.com"
    body = client.get("/sites/EXAMPLE.com/history").json()
    assert [entry["id"] for entry in body["scans"]] == [created["id"]]


def test_history_of_a_host_never_scanned_is_404():
    response = client.get("/sites/example.com/history")
    assert response.status_code == 404
    assert response.json()["detail"] == "No scans recorded for example.com."


def test_history_honours_limit(monkeypatch):
    for path in ("/1", "/2", "/3"):
        _scan(monkeypatch, f"https://example.com{path}")
    body = client.get("/sites/example.com/history", params={"limit": 2}).json()
    assert len(body["scans"]) == 2


@pytest.mark.parametrize("limit", [0, HISTORY_MAX_LIMIT + 1])
def test_history_rejects_a_limit_out_of_range(limit):
    assert client.get("/sites/example.com/history", params={"limit": limit}).status_code == 422


def test_history_rejects_an_over_long_host():
    assert client.get(f"/sites/{'a' * 256}/history").status_code == 422


# --- Start-up ------------------------------------------------------------------------------


def test_the_app_refuses_to_start_without_a_database_url(monkeypatch):
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    # Entering the TestClient runs the lifespan, which is where the check lives.
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"), TestClient(app):
        pass


def test_the_app_starts_when_a_database_url_is_set(monkeypatch):
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://u:p@db/scan")  # checked, not dialled
    with TestClient(app) as started:
        assert started.get("/health").status_code == 200
