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
    host: "example.com",
    score: 72,
    duration_ms: 431,
    created_at: "2026-12-02T21:00:00Z",
    issues: [apiIssue()],
    counts: { critical: 1, serious: 0, moderate: 0, minor: 0 },
    ...overrides,
  };
}
