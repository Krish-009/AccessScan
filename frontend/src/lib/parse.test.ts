import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { parseHistory, parseReport, ResponseShapeError } from "./parse.ts";
import { apiHistory, apiHistoryEntry, apiIssue, apiReport } from "./test-data.ts";

describe("parseReport", () => {
  it("converts the API's report to the front end's shape", () => {
    const report = parseReport(apiReport());
    assert.deepEqual(report, {
      id: "3f1c9a52-8d0e-4f43-9a6b-2c5d7e8f9a01",
      url: "https://example.com/",
      queryHidden: false,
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

  it("keeps the mark of a hidden query string", () => {
    assert.equal(parseReport(apiReport({ query_hidden: true })).queryHidden, true);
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
    ["a missing query_hidden", apiReport({ query_hidden: undefined })],
    ["a query_hidden sent as a string", apiReport({ query_hidden: "false" })],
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

describe("parseHistory", () => {
  it("converts the API's history to the front end's shape, keeping its order", () => {
    assert.deepEqual(parseHistory(apiHistory()), {
      host: "example.com",
      scans: [
        {
          id: "3f1c9a52-8d0e-4f43-9a6b-2c5d7e8f9a01",
          url: "https://example.com/",
          queryHidden: false,
          score: 72,
          createdAt: "2026-12-02T21:00:00Z",
        },
        {
          id: "0b7e4d21-5c3a-4e8f-b1d2-9a6c8e0f1234",
          url: "https://example.com/about",
          queryHidden: true,
          score: 58,
          createdAt: "2026-11-30T09:15:00Z",
        },
      ],
    });
  });

  it("accepts a history with no scans", () => {
    assert.deepEqual(parseHistory(apiHistory({ scans: [] })).scans, []);
  });

  it("ignores fields it does not use", () => {
    const body = apiHistory({ scans: [apiHistoryEntry({ issues: "ignored" })], extra: 1 });
    assert.deepEqual(Object.keys(parseHistory(body)), ["host", "scans"]);
    assert.deepEqual(Object.keys(parseHistory(body).scans[0] ?? {}), [
      "id",
      "url",
      "queryHidden",
      "score",
      "createdAt",
    ]);
  });

  const malformed: Array<[string, unknown]> = [
    ["a non-object body", []],
    ["null", null],
    ["a missing host", apiHistory({ host: undefined })],
    ["scans that are not a list", apiHistory({ scans: { 0: apiHistoryEntry() } })],
    ["an entry that is not an object", apiHistory({ scans: ["3f1c9a52"] })],
    ["an entry without an id", apiHistory({ scans: [apiHistoryEntry({ id: undefined })] })],
    ["an entry without a URL", apiHistory({ scans: [apiHistoryEntry({ url: null })] })],
    [
      "an entry without query_hidden",
      apiHistory({ scans: [apiHistoryEntry({ query_hidden: undefined })] }),
    ],
    ["a score above 100", apiHistory({ scans: [apiHistoryEntry({ score: 101 })] })],
    ["a fractional score", apiHistory({ scans: [apiHistoryEntry({ score: 58.5 })] })],
    [
      "an unreadable timestamp",
      apiHistory({ scans: [apiHistoryEntry({ created_at: "last week" })] }),
    ],
  ];
  for (const [name, body] of malformed) {
    it(`rejects ${name}`, () => {
      assert.throws(() => parseHistory(body), ResponseShapeError);
    });
  }
});
