import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { parseIssue, parseReport } from "./parse.ts";
import {
  countBySeverity,
  formatDuration,
  groupBySeverity,
  pluralize,
  scoreBand,
  severityLabel,
} from "./report.ts";
import { recallReport, rememberReport } from "./report-cache.ts";
import { apiIssue, apiReport } from "./test-data.ts";

const issue = (severity: string, ruleId: string) =>
  parseIssue(apiIssue({ severity, rule_id: ruleId }));

describe("groupBySeverity", () => {
  it("orders groups most severe first, keeping the API's order inside each", () => {
    const issues = [
      issue("minor", "h1-count"),
      issue("critical", "img-alt"),
      issue("serious", "html-lang"),
      issue("critical", "button-name"),
    ];
    const groups = groupBySeverity(issues);
    assert.deepEqual(
      groups.map((g) => [g.severity, g.issues.map((i) => i.ruleId)]),
      [
        ["critical", ["img-alt", "button-name"]],
        ["serious", ["html-lang"]],
        ["minor", ["h1-count"]],
      ],
    );
  });

  it("returns no groups for no issues", () => {
    assert.deepEqual(groupBySeverity([]), []);
  });
});

describe("countBySeverity", () => {
  it("counts every severity, zero included", () => {
    const counts = countBySeverity([issue("serious", "a"), issue("serious", "b")]);
    assert.deepEqual(counts, { critical: 0, serious: 2, moderate: 0, minor: 0 });
  });
});

describe("scoreBand", () => {
  it("uses the 90 and 50 boundaries", () => {
    assert.equal(scoreBand(100).tone, "good");
    assert.equal(scoreBand(90).tone, "good");
    assert.equal(scoreBand(89).tone, "fair");
    assert.equal(scoreBand(50).tone, "fair");
    assert.equal(scoreBand(49).tone, "poor");
    assert.equal(scoreBand(0).tone, "poor");
  });
});

describe("formatting", () => {
  it("formats durations", () => {
    assert.equal(formatDuration(431), "431 ms");
    assert.equal(formatDuration(999), "999 ms");
    assert.equal(formatDuration(1000), "1.0 s");
    assert.equal(formatDuration(12_345), "12.3 s");
  });

  it("labels severities", () => {
    assert.equal(severityLabel("critical"), "Critical");
  });

  it("pluralizes", () => {
    assert.equal(pluralize(0, "issue"), "0 issues");
    assert.equal(pluralize(1, "issue"), "1 issue");
    assert.equal(pluralize(2, "issue"), "2 issues");
  });
});

describe("report cache", () => {
  it("keeps only the latest report", () => {
    const first = parseReport(apiReport({ id: "first" }));
    const second = parseReport(apiReport({ id: "second" }));
    rememberReport(first);
    assert.equal(recallReport("first"), first);
    rememberReport(second);
    assert.equal(recallReport("first"), undefined);
    assert.equal(recallReport("second"), second);
  });
});
