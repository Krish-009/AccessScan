import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { parseReport, ResponseShapeError } from "./parse.ts";
import { apiIssue, apiReport } from "./test-data.ts";

describe("parseReport", () => {
  it("converts the API's report to the front end's shape", () => {
    const report = parseReport(apiReport());
    assert.deepEqual(report, {
      id: "3f1c9a52-8d0e-4f43-9a6b-2c5d7e8f9a01",
      url: "https://example.com/",
      host: "example.com",
      score: 72,
      durationMs: 431,
      createdAt: "2026-12-02T21:00:00Z",
      issues: [
        {
          ruleId: "img-alt",
          wcag: "1.1.1",
          wcagUrl: "https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html",
          severity: "critical",
          message: "Image has no alt attribute.",
          snippet: '<img src="logo.png">',
          fix: "Add an alt attribute that describes the image.",
        },
      ],
    });
  });

  it("accepts a report with no issues", () => {
    assert.deepEqual(parseReport(apiReport({ issues: [] })).issues, []);
  });

  it("accepts a best-practice issue with no WCAG criterion", () => {
    const [issue] = parseReport(apiReport({ issues: [apiIssue({ wcag: null, wcag_url: null })] }))
      .issues;
    assert.equal(issue?.wcag, null);
    assert.equal(issue?.wcagUrl, null);
  });

  it("drops a documentation link that does not point at the W3C", () => {
    for (const wcag_url of ["javascript:alert(1)", "https://evil.example/wcag", "//w3.org/WAI/"]) {
      const [issue] = parseReport(apiReport({ issues: [apiIssue({ wcag_url })] })).issues;
      assert.equal(issue?.wcagUrl, null, wcag_url);
    }
  });

  it("keeps the snippet as the exact text the API sent", () => {
    const snippet = '<a href="javascript:alert(1)" onclick="x()">here</a>';
    const [issue] = parseReport(apiReport({ issues: [apiIssue({ snippet })] })).issues;
    assert.equal(issue?.snippet, snippet);
  });

  const malformed: Array<[string, unknown]> = [
    ["a non-object body", ["not", "a", "report"]],
    ["null", null],
    ["a missing id", apiReport({ id: undefined })],
    ["a score above 100", apiReport({ score: 101 })],
    ["a negative score", apiReport({ score: -1 })],
    ["a fractional score", apiReport({ score: 72.5 })],
    ["a score sent as a string", apiReport({ score: "72" })],
    ["a negative duration", apiReport({ duration_ms: -5 })],
    ["an unreadable timestamp", apiReport({ created_at: "yesterday" })],
    ["issues that are not a list", apiReport({ issues: {} })],
    ["an unknown severity", apiReport({ issues: [apiIssue({ severity: "blocker" })] })],
    ["an issue without a fix", apiReport({ issues: [apiIssue({ fix: undefined })] })],
    ["a numeric WCAG criterion", apiReport({ issues: [apiIssue({ wcag: 1.1 })] })],
  ];
  for (const [name, body] of malformed) {
    it(`rejects ${name}`, () => {
      assert.throws(() => parseReport(body), ResponseShapeError);
    });
  }
});
