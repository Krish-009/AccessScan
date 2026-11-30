"""API contract tests: health, the scan endpoint, and the models it serialises."""

import pytest
from fastapi.testclient import TestClient

from accessscan import __version__
from accessscan.main import app
from accessscan.models import SNIPPET_MAX_CHARS, Issue, Severity

client = TestClient(app)


def test_health_reports_ok_and_version():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_scans_returns_a_report_shaped_body():
    response = client.post("/scans", json={"url": "https://example.com/about"})
    assert response.status_code == 200

    body = response.json()
    assert body["url"] == "https://example.com/about"
    assert body["host"] == "example.com"
    assert 0 <= body["score"] <= 100
    assert body["issues"] == []
    assert body["id"]
    assert body["counts"] == {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}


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
