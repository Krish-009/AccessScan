import type { HistoryEntry } from "./types.ts";

/** The plot area inside the chart, in SVG user units (pixels). */
export interface PlotBox {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

export interface PlottedScan {
  scan: HistoryEntry;
  x: number;
  y: number;
}

/**
 * Oldest first. The API sends newest first; reversing before the (stable) sort keeps scans
 * with the same timestamp oldest first too.
 */
export function oldestFirst(scans: readonly HistoryEntry[]): HistoryEntry[] {
  return [...scans].reverse().sort((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt));
}

/**
 * Positions each scan in `box`: time runs left to right, so uneven gaps between scans stay
 * uneven, and the score runs 0 (bottom) to 100 (top). A lone scan, or scans all made at the
 * same moment, sit in the middle.
 */
export function plotScans(scans: readonly HistoryEntry[], box: PlotBox): PlottedScan[] {
  const ordered = oldestFirst(scans);
  const times = ordered.map((scan) => Date.parse(scan.createdAt));
  const first = times[0] ?? 0;
  const span = (times[times.length - 1] ?? 0) - first;
  const width = box.right - box.left;
  const height = box.bottom - box.top;
  return ordered.map((scan, index) => ({
    scan,
    x: span === 0 ? box.left + width / 2 : box.left + (((times[index] ?? first) - first) / span) * width,
    y: box.bottom - (scan.score / 100) * height,
  }));
}

/** Index of the point nearest `x` (the first of a tie), or -1 if there are none. */
export function nearestIndex(points: readonly { x: number }[], x: number): number {
  let best = -1;
  let bestDistance = Number.POSITIVE_INFINITY;
  points.forEach((point, index) => {
    const distance = Math.abs(point.x - x);
    if (distance < bestDistance) {
      best = index;
      bestDistance = distance;
    }
  });
  return best;
}

/** Whether every point can wear a marker without touching its neighbour. */
export function markersFit(points: readonly { x: number }[], minGap: number): boolean {
  return points.every((point, index) => {
    const previous = points[index - 1];
    return previous === undefined || point.x - previous.x >= minGap;
  });
}

/** One plain sentence about the scores: the chart's description, and the page's summary. */
export function summarizeScores(
  scans: readonly HistoryEntry[],
  formatDate: (iso: string) => string,
): string {
  const ordered = oldestFirst(scans);
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  if (first === undefined || last === undefined) return "No scans have been recorded yet.";
  if (ordered.length === 1) {
    return `1 scan, on ${formatDate(first.createdAt)}, with a score of ${first.score}.`;
  }
  const scores = ordered.map((scan) => scan.score);
  const change = last.score - first.score;
  const trend = change > 0 ? `up ${change}` : change < 0 ? `down ${-change}` : "no change";
  const from = formatDate(first.createdAt);
  const to = formatDate(last.createdAt);
  const when = from === to ? `on ${from}` : `from ${from} to ${to}`;
  return (
    `${ordered.length} scans ${when}. ` +
    `The score went from ${first.score} to ${last.score} (${trend}). ` +
    `Lowest ${Math.min(...scores)}, highest ${Math.max(...scores)}.`
  );
}
