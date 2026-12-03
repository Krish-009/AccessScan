"""Rate limiting, the scan cache and CORS, seen through the API (main.py)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from accessscan.cache import ScanCache, cache_key
from accessscan.config import Settings
from accessscan.fetcher import FetchError, FetchResult
from accessscan.main import app, get_rate_limiter, get_scan_cache, get_settings, settings
from accessscan.ratelimit import RateLimiter

client = TestClient(app)

PAGE = (
    "<!doctype html><html lang='en'><head><title>T</title></head>"
    "<body><h1>T</h1><img src='/a.png'></body></html>"
)
FRONT_END = settings.frontend_origins[0]


@pytest.fixture
def fetches(monkeypatch):
    """Serve PAGE for every URL, and record each URL actually fetched."""
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return FetchResult(url=url, content_type="text/html", html=PAGE)

    monkeypatch.setattr("accessscan.main.fetch", fake_fetch)
    return seen


def _use(dependency, instance):
    app.dependency_overrides[dependency] = lambda: instance  # conftest undoes these


def _post(url="https://example.com/", headers=None):
    return client.post("/scans", json={"url": url}, headers=headers)


# --- Rate limiting -------------------------------------------------------------------------


def test_the_scan_after_the_limit_is_refused_with_retry_after(fetches, clock):
    _use(get_rate_limiter, RateLimiter(limit=2, clock=clock))
    assert _post("https://example.com/1").status_code == 200
    assert _post("https://example.com/2").status_code == 200

    clock.advance(15)
    refused = _post("https://example.com/3")
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "45"
    assert refused.json()["detail"] == "Too many scans. Try again in 45 seconds."
    assert len(fetches) == 2  # a refused scan never reaches the network


def test_cache_hits_count_towards_the_limit(fetches):
    # Every scan request counts, so the cache can't be used to probe without limit.
    _use(get_rate_limiter, RateLimiter(limit=1))
    assert _post().status_code == 200
    assert _post().status_code == 429


def test_reading_reports_and_history_is_not_limited(fetches):
    _use(get_rate_limiter, RateLimiter(limit=1))
    created = _post().json()
    assert _post().status_code == 429
    assert client.get(f"/scans/{created['id']}").status_code == 200
    assert client.get("/sites/example.com/history").status_code == 200
    assert client.get("/health").status_code == 200


def test_a_forged_forwarded_for_does_not_buy_a_fresh_budget(fetches):
    # The default trusts no proxy, so the header is ignored and both share the peer's limit.
    _use(get_rate_limiter, RateLimiter(limit=1))
    assert _post(headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 200
    assert _post(headers={"X-Forwarded-For": "198.51.100.2"}).status_code == 429


def test_behind_a_trusted_proxy_each_forwarded_client_has_its_own_budget(fetches):
    _use(get_settings, Settings(trusted_proxy_hops=1))
    _use(get_rate_limiter, RateLimiter(limit=1))
    first = {"X-Forwarded-For": "198.51.100.1"}
    second = {"X-Forwarded-For": "198.51.100.2"}
    assert _post("https://example.com/1", headers=first).status_code == 200
    assert _post("https://example.com/2", headers=second).status_code == 200
    assert _post("https://example.com/3", headers=first).status_code == 429


# --- Cache ---------------------------------------------------------------------------------


def test_a_repeat_scan_returns_the_saved_report_without_fetching(fetches):
    first = _post()
    second = _post()
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"
    assert second.json() == first.json()  # same id, same timestamp: it is the same report
    assert len(fetches) == 1
    history = client.get("/sites/example.com/history").json()
    assert len(history["scans"]) == 1  # a cache hit adds nothing to the history


def test_another_spelling_of_the_url_is_a_hit(fetches):
    first = _post("https://example.com/a")
    second = _post("HTTPS://EXAMPLE.com/a#top")
    assert second.headers["X-Cache"] == "HIT"
    assert second.json()["id"] == first.json()["id"]


def test_a_different_url_is_a_miss(fetches):
    _post("https://example.com/a")
    assert _post("https://example.com/b").headers["X-Cache"] == "MISS"
    assert len(fetches) == 2


def test_after_ten_minutes_the_page_is_scanned_again(fetches, clock):
    _use(get_scan_cache, ScanCache(clock=clock))
    first = _post().json()
    clock.advance(600)
    again = _post()
    assert again.headers["X-Cache"] == "MISS"
    assert again.json()["id"] != first["id"]
    assert len(client.get("/sites/example.com/history").json()["scans"]) == 2


def test_a_failed_fetch_is_not_cached(monkeypatch, fetches):
    def refuse(_url):
        raise FetchError("https://example.com/ timed out.")

    with monkeypatch.context() as patch:
        patch.setattr("accessscan.main.fetch", refuse)
        assert _post().status_code == 400
    # The site recovered; the earlier failure must not be served from the cache.
    retry = _post()
    assert retry.status_code == 200
    assert retry.headers["X-Cache"] == "MISS"


def test_a_cached_id_with_no_saved_report_is_treated_as_a_miss(fetches):
    cache = ScanCache()
    cache.put(cache_key("https://example.com/"), str(uuid.uuid4()))
    _use(get_scan_cache, cache)
    response = _post()
    assert response.status_code == 200
    assert response.headers["X-Cache"] == "MISS"
    assert cache.get(cache_key("https://example.com/")) == response.json()["id"]


# --- CORS ----------------------------------------------------------------------------------


def _preflight(origin):
    return client.options(
        "/scans",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )


def test_the_front_end_may_post_scans_from_a_browser():
    response = _preflight(FRONT_END)
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == FRONT_END
    assert "POST" in response.headers["Access-Control-Allow-Methods"]


def test_any_other_origin_is_refused():
    response = _preflight("https://evil.example")
    assert response.status_code == 400
    assert "Access-Control-Allow-Origin" not in response.headers


def test_the_front_end_can_read_the_cache_and_retry_headers(fetches):
    _use(get_rate_limiter, RateLimiter(limit=1))
    ok = _post(headers={"Origin": FRONT_END})
    assert ok.headers["Access-Control-Allow-Origin"] == FRONT_END
    exposed = {h.strip().lower() for h in ok.headers["Access-Control-Expose-Headers"].split(",")}
    assert {"retry-after", "x-cache"} <= exposed

    # A 429 carries the CORS headers too, or the browser would hide it from the front end.
    refused = _post(headers={"Origin": FRONT_END})
    assert refused.status_code == 429
    assert refused.headers["Access-Control-Allow-Origin"] == FRONT_END
