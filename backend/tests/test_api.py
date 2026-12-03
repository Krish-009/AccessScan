"""API contract tests: health, the scan endpoint, and the models it serialises."""

import pytest
from fastapi.testclient import TestClient

from accessscan import __version__
from accessscan.fetcher import BlockedURLError, FetchError, FetchResult
from accessscan.main import app
from accessscan.models import SNIPPET_MAX_CHARS, Issue, Severity

client = TestClient(app)

PAGE = (
    "<!doctype html><html lang='en'><head><title>About</title></head>"
    "<body><h1>About</h1></body></html>"
)


def _serve(monkeypatch, html=PAGE, url="https://example.com/about"):
    """Replace the fetcher with one that returns `html`.

    The real fetcher has its own suite in test_fetcher.py; these tests cover how the API
    translates its outcomes, so the network layer is substituted wholesale.
    """
    monkeypatch.setattr(
        "accessscan.main.fetch",
        lambda _requested: FetchResult(url=url, content_type="text/html", html=html),
    )


def _fail(monkeypatch, error):
    def raise_it(_requested):
        raise error

    monkeypatch.setattr("accessscan.main.fetch", raise_it)


def test_health_reports_ok_and_version():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_scans_returns_a_report_shaped_body(monkeypatch):
    _serve(monkeypatch)
    response = client.post("/scans", json={"url": "https://example.com/about"})
    assert response.status_code == 200

    body = response.json()
    assert body["url"] == "https://example.com/about"
    assert body["host"] == "example.com"
    assert body["score"] == 100  # PAGE is compliant
    assert body["issues"] == []
    assert body["id"]
    assert body["counts"] == {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}


def test_scans_serialises_the_issues_the_rules_found(monkeypatch):
    # Compliant apart from the one image, so the image is the only issue.
    _serve(monkeypatch, html=PAGE.replace("</h1>", '</h1><img src="/a.png">'))
    body = client.post("/scans", json={"url": "https://example.com/"}).json()

    assert body["counts"] == {"critical": 1, "serious": 0, "moderate": 0, "minor": 0}
    assert body["score"] == 82  # one critical issue (D28 worked example)
    issue = body["issues"][0]
    assert issue["rule_id"] == "image-alt"
    assert issue["severity"] == "critical"
    assert issue["wcag"] == "1.1.1"
    assert issue["wcag_url"].endswith("non-text-content.html")
    assert "/a.png" in issue["snippet"]
    assert issue["fix"]


def test_scans_reports_the_url_it_actually_landed_on(monkeypatch):
    # After a redirect the report must name the final page, not what the user typed.
    _serve(monkeypatch, url="https://www.example.org/final")
    body = client.post("/scans", json={"url": "https://example.com/start"}).json()
    assert body["url"] == "https://www.example.org/final"
    assert body["host"] == "www.example.org"


@pytest.mark.parametrize(
    "error",
    [
        BlockedURLError("10.0.0.5 is not a public internet address."),
        FetchError("https://example.com/ returned HTTP 404."),
    ],
)
def test_scans_maps_fetch_problems_to_400_with_the_reason(monkeypatch, error):
    _fail(monkeypatch, error)
    response = client.post("/scans", json={"url": "https://example.com/"})
    assert response.status_code == 400
    assert response.json()["detail"] == str(error)


@pytest.mark.parametrize("payload", [{}, {"url": ""}, {"url": "x" * 2049}])
def test_scans_rejects_an_unusable_url_field(payload):
    assert client.post("/scans", json=payload).status_code == 422


def test_issue_truncates_an_over_long_snippet():
    issue = Issue(
        rule_id="img-alt",
        wcag="1.1.1",
        severity=Severity.CRITICAL,
        message="Image has no alt attribute.",
        snippet="<img src='" + "a" * 500 + "'>",
        fix="Add an alt attribute describing the image.",
    )
    assert len(issue.snippet) == SNIPPET_MAX_CHARS
    assert issue.snippet.endswith("…")


def test_issue_links_to_the_wcag_understanding_page():
    common = {
        "rule_id": "r",
        "severity": Severity.MINOR,
        "message": "m",
        "snippet": "<p>",
        "fix": "f",
    }
    assert Issue(wcag="1.1.1", **common).wcag_url == (
        "https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html"
    )
    # Rule 8 (multiple h1) is a best practice with no success criterion behind it.
    assert Issue(wcag=None, **common).wcag_url is None
