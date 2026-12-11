// Shared test data: an API report body as backend/src/accessscan/models.py serializes it.
// Imported only by *.test.ts files.

export function apiIssue(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    rule_id: "img-alt",
    wcag: "1.1.1",
    wcag_url: "https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html",
    severity: "critical",
    message: "Image has no alt attribute.",
    snippet: '<img src="logo.png">',
    fix: "Add an alt attribute that describes the image.",
    ...overrides,
  };
}

export function apiReport(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "3f1c9a52-8d0e-4f43-9a6b-2c5d7e8f9a01",
    url: "https://example.com/",
    query_hidden: false,
    host: "example.com",
    score: 72,
    duration_ms: 431,
    created_at: "2026-12-02T21:00:00Z",
    issues: [apiIssue()],
    counts: { critical: 1, serious: 0, moderate: 0, minor: 0 },
    ...overrides,
  };
}

export function apiHistoryEntry(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "3f1c9a52-8d0e-4f43-9a6b-2c5d7e8f9a01",
    url: "https://example.com/",
    query_hidden: false,
    score: 72,
    created_at: "2026-12-02T21:00:00Z",
    ...overrides,
  };
}

/** Two scans of example.com, newest first, as `GET /sites/{host}/history` sends them. */
export function apiHistory(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    host: "example.com",
    scans: [
      apiHistoryEntry(),
      apiHistoryEntry({
        id: "0b7e4d21-5c3a-4e8f-b1d2-9a6c8e0f1234",
        url: "https://example.com/about",
        query_hidden: true,
        score: 58,
        created_at: "2026-11-30T09:15:00Z",
      }),
    ],
    ...overrides,
  };
}
