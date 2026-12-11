"""Pydantic models that define the public API contract."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, computed_field, field_validator

from accessscan.privacy import public_url

SNIPPET_MAX_CHARS = 200
URL_MAX_CHARS = 2048

# A report can't be made with anything else, whether from a scan or from the database (D55).
PublicURL = Annotated[str, AfterValidator(public_url)]

_UNDERSTANDING_BASE = "https://www.w3.org/WAI/WCAG22/Understanding"

# Success criterion -> slug of its WCAG 2.2 "Understanding" page. Only the criteria the
# twelve rules cite are listed; an unknown criterion yields no link rather than a guess.
_UNDERSTANDING_SLUGS = {
    "1.1.1": "non-text-content",
    "1.2.2": "captions-prerecorded",
    "1.3.1": "info-and-relationships",
    "1.4.4": "resize-text",
    "2.4.2": "page-titled",
    "2.4.4": "link-purpose-in-context",
    "3.1.1": "language-of-page",
    "4.1.2": "name-role-value",
}


class Severity(enum.StrEnum):
    CRITICAL = "critical"
    SERIOUS = "serious"
    MODERATE = "moderate"
    MINOR = "minor"


class Issue(BaseModel):
    """One accessibility problem found on a page."""

    rule_id: str
    wcag: str | None = None
    severity: Severity
    message: str
    snippet: str = Field(max_length=SNIPPET_MAX_CHARS)
    fix: str

    @field_validator("snippet", mode="before")
    @classmethod
    def _truncate_snippet(cls, value: object) -> object:
        # Rules extract snippets from arbitrary markup, so an over-long one is normal input,
        # not a caller error: truncate instead of failing the whole scan.
        if isinstance(value, str) and len(value) > SNIPPET_MAX_CHARS:
            return value[: SNIPPET_MAX_CHARS - 1] + "…"
        return value

    @computed_field
    @property
    def wcag_url(self) -> str | None:
        slug = _UNDERSTANDING_SLUGS.get(self.wcag or "")
        return f"{_UNDERSTANDING_BASE}/{slug}.html" if slug else None


class ScanRequest(BaseModel):
    """Body of `POST /scans`."""

    url: str = Field(min_length=1, max_length=URL_MAX_CHARS)


class ScanReport(BaseModel):
    """Result of scanning one page. `id` is what shareable report links address."""

    id: str
    url: PublicURL
    query_hidden: bool = False
    """The URL had a query string, so this may not be the only page at `url`."""
    host: str
    score: int = Field(ge=0, le=100)
    duration_ms: int = Field(ge=0)
    created_at: datetime
    issues: list[Issue] = Field(default_factory=list)

    @computed_field
    @property
    def counts(self) -> dict[str, int]:
        return {
            severity.value: sum(1 for issue in self.issues if issue.severity == severity)
            for severity in Severity
        }


class HistoryEntry(BaseModel):
    """One scan in a site's history: enough to plot it and to link to the full report."""

    id: str
    url: PublicURL
    query_hidden: bool = False
    score: int = Field(ge=0, le=100)
    created_at: datetime


class SiteHistory(BaseModel):
    """Body of `GET /sites/{host}/history`, newest scan first."""

    host: str
    scans: list[HistoryEntry]
