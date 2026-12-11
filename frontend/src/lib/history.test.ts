import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  markersFit,
  nearestIndex,
  oldestFirst,
  plotScans,
  summarizeScores,
  type PlotBox,
} from "./history.ts";
import type { HistoryEntry } from "./types.ts";

function scan(id: string, score: number, createdAt: string): HistoryEntry {
  return { id, url: `https://example.com/${id}`, queryHidden: false, score, createdAt };
}

// Newest first, as the API sends them: 1 Dec, 3 Dec, then 4 Dec (two days, then one).
const SCANS = [
  scan("c", 90, "2026-12-04T00:00:00Z"),
  scan("b", 40, "2026-12-03T00:00:00Z"),
  scan("a", 60, "2026-12-01T00:00:00Z"),
];

const BOX: PlotBox = { left: 40, right: 340, top: 10, bottom: 210 };

/** A stand-in for Intl, so the tests don't depend on the machine's locale. */
const day = (iso: string) => iso.slice(0, 10);

describe("oldestFirst", () => {
  it("reverses the API's newest-first order", () => {
    assert.deepEqual(
      oldestFirst(SCANS).map((s) => s.id),
      ["a", "b", "c"],
    );
  });

  it("keeps scans with the same timestamp oldest first", () => {
    const same = "2026-12-01T00:00:00Z";
    // The API lists the later of two same-instant scans first.
    assert.deepEqual(
      oldestFirst([scan("later", 1, same), scan("earlier", 2, same)]).map((s) => s.id),
      ["earlier", "later"],
    );
  });

  it("does not change the list it is given", () => {
    const copy = [...SCANS];
    oldestFirst(SCANS);
    assert.deepEqual(SCANS, copy);
  });
});

describe("plotScans", () => {
  it("spaces scans by time and puts higher scores higher", () => {
    const points = plotScans(SCANS, BOX);
    assert.deepEqual(
      points.map((p) => [p.scan.id, p.x, p.y]),
      [
        ["a", 40, 90], // first scan at the left edge; 60/100 of the way up
        ["b", 240, 130], // 2 of 3 days in
        ["c", 340, 30], // last scan at the right edge
      ],
    );
  });

  it("maps score 0 to the bottom and 100 to the top", () => {
    const points = plotScans(
      [scan("hi", 100, "2026-12-02T00:00:00Z"), scan("lo", 0, "2026-12-01T00:00:00Z")],
      BOX,
    );
    assert.deepEqual(
      points.map((p) => p.y),
      [210, 10],
    );
  });

  it("centres a lone scan, and scans made at the same moment", () => {
    assert.deepEqual(
      plotScans([scan("a", 50, "2026-12-01T00:00:00Z")], BOX).map((p) => p.x),
      [190],
    );
    const same = "2026-12-01T00:00:00Z";
    assert.deepEqual(
      plotScans([scan("b", 50, same), scan("a", 70, same)], BOX).map((p) => p.x),
      [190, 190],
    );
  });

  it("plots nothing for no scans", () => {
    assert.deepEqual(plotScans([], BOX), []);
  });
});

describe("nearestIndex", () => {
  const points = [{ x: 0 }, { x: 100 }, { x: 300 }];

  it("finds the point closest to x", () => {
    assert.equal(nearestIndex(points, -50), 0);
    assert.equal(nearestIndex(points, 140), 1);
    assert.equal(nearestIndex(points, 210), 2);
    assert.equal(nearestIndex(points, 999), 2);
  });

  it("takes the first of two equally close points", () => {
    assert.equal(nearestIndex(points, 50), 0);
  });

  it("returns -1 when there are no points", () => {
    assert.equal(nearestIndex([], 10), -1);
  });
});

describe("markersFit", () => {
  it("is true when every gap is wide enough", () => {
    assert.equal(markersFit([{ x: 0 }, { x: 14 }, { x: 40 }], 14), true);
    assert.equal(markersFit([{ x: 5 }], 14), true);
    assert.equal(markersFit([], 14), true);
  });

  it("is false when any two neighbours are too close", () => {
    assert.equal(markersFit([{ x: 0 }, { x: 100 }, { x: 110 }], 14), false);
  });
});

describe("summarizeScores", () => {
  it("describes the range, the change and the extremes, oldest to newest", () => {
    assert.equal(
      summarizeScores(SCANS, day),
      "3 scans from 2026-12-01 to 2026-12-04. The score went from 60 to 90 (up 30). " +
        "Lowest 40, highest 90.",
    );
  });

  it("says when the score fell or did not change", () => {
    const fell = [scan("b", 55, "2026-12-02T00:00:00Z"), scan("a", 70, "2026-12-01T00:00:00Z")];
    assert.match(summarizeScores(fell, day), /from 70 to 55 \(down 15\)/);
    const flat = [scan("b", 70, "2026-12-02T00:00:00Z"), scan("a", 70, "2026-12-01T00:00:00Z")];
    assert.match(summarizeScores(flat, day), /from 70 to 70 \(no change\)/);
  });

  it("names the day once when every scan was on it", () => {
    const sameDay = [scan("b", 50, "2026-12-01T18:00:00Z"), scan("a", 40, "2026-12-01T09:00:00Z")];
    assert.match(summarizeScores(sameDay, day), /^2 scans on 2026-12-01\. /);
  });

  it("describes a single scan", () => {
    assert.equal(
      summarizeScores([scan("a", 72, "2026-12-02T21:00:00Z")], day),
      "1 scan, on 2026-12-02, with a score of 72.",
    );
  });

  it("says when there are no scans", () => {
    assert.equal(summarizeScores([], day), "No scans have been recorded yet.");
  });
});
