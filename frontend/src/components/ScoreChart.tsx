"use client";

import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
} from "react";

import { formatDate, formatTimestamp } from "@/lib/format";
import { markersFit, nearestIndex, plotScans, type PlottedScan } from "@/lib/history";
import type { HistoryEntry } from "@/lib/types";
import { pageLabel } from "@/lib/url";

// Layout in pixels. The right margin leaves room for the latest score's label.
const HEIGHT = 240;
const MARGIN = { top: 16, right: 44, bottom: 36, left: 40 };
const Y_TICKS = [0, 25, 50, 75, 100];
/** Below this gap between neighbours, only the latest and the active scan get a marker. */
const MARKER_MIN_GAP = 14;

// The one series colour: slot 1 of the dataviz palette, 3:1 or more on the white card (D43).
// Grid, axis and text use the page's slate tokens; text never wears the series colour.
const SERIES = "#257de0";

/** Text for the live region when the keyboard moves to a scan. */
function describeScan(scan: HistoryEntry, host: string): string {
  return `Score ${scan.score} out of 100, ${formatTimestamp(scan.createdAt)}, ${pageLabel(scan.url, host)}`;
}

/** Tracks an element's content width; `fallback` until the first measurement. */
function useWidth(ref: RefObject<HTMLElement | null>, fallback: number): number {
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    // A ResizeObserver reports the current size as soon as it starts observing.
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.floor(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

/**
 * The scores as a line over time. The SVG is one image with a name and a description; the
 * page's table lists every value, so the tooltip only adds to it.
 */
export function ScoreChart({
  host,
  scans,
  labelledBy,
  describedBy,
}: {
  /** The site's host: scans on it are labelled by their path. */
  host: string;
  /** At least two scans: one scan is a number, not a trend. */
  scans: readonly HistoryEntry[];
  /** Id of the element that names the chart. */
  labelledBy: string;
  /** Id of the element that summarises it. */
  describedBy: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const width = useWidth(containerRef, 640);
  const [active, setActive] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const focused = useRef(false);

  const box = {
    left: MARGIN.left,
    right: Math.max(MARGIN.left + 1, width - MARGIN.right),
    top: MARGIN.top,
    bottom: HEIGHT - MARGIN.bottom,
  };
  const points = plotScans(scans, box);
  const lastIndex = points.length - 1;
  const first = points[0];
  const last = points[lastIndex];
  if (first === undefined || last === undefined) return null;

  const current = active === null ? undefined : points[active];
  const allMarkers = markersFit(points, MARKER_MIN_GAP);
  // Same calendar day at both ends: the dates alone would not tell them apart.
  const sameDay = formatDate(first.scan.createdAt) === formatDate(last.scan.createdAt);
  const axisLabel = sameDay ? formatTimestamp : formatDate;
  const linePath = points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x},${p.y}`).join(" ");
  const areaPath = `${linePath} L${last.x},${box.bottom} L${first.x},${box.bottom} Z`;

  function pointAt(event: PointerEvent<SVGSVGElement>) {
    const left = event.currentTarget.getBoundingClientRect().left;
    setActive(nearestIndex(points, event.clientX - left));
  }

  function onKeyDown(event: KeyboardEvent<SVGSVGElement>) {
    const from = active ?? lastIndex;
    let next: number;
    switch (event.key) {
      case "ArrowLeft":
        next = Math.max(0, from - 1);
        break;
      case "ArrowRight":
        next = Math.min(lastIndex, from + 1);
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = lastIndex;
        break;
      case "Escape":
        setActive(null);
        return;
      default:
        return;
    }
    event.preventDefault();
    setActive(next);
    const point = points[next];
    if (point) setAnnouncement(describeScan(point.scan, host));
  }

  return (
    <div ref={containerRef} className="relative">
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        tabIndex={0}
        onPointerMove={pointAt}
        onPointerDown={pointAt}
        onPointerLeave={() => {
          if (!focused.current) setActive(null);
        }}
        onFocus={() => {
          focused.current = true;
          setActive((index) => index ?? lastIndex);
        }}
        onBlur={() => {
          focused.current = false;
          setActive(null);
        }}
        onKeyDown={onKeyDown}
        className="block touch-pan-y"
      >
        {Y_TICKS.map((tick) => {
          const y = box.bottom - (tick / 100) * (box.bottom - box.top);
          return (
            <g key={tick}>
              <line
                x1={box.left}
                x2={box.right}
                y1={y}
                y2={y}
                strokeWidth={1}
                className={tick === 0 ? "stroke-slate-300" : "stroke-slate-200"}
                shapeRendering="crispEdges"
              />
              <text
                x={box.left - 8}
                y={y}
                textAnchor="end"
                dominantBaseline="middle"
                className="fill-slate-600 text-xs tabular-nums"
              >
                {tick}
              </text>
            </g>
          );
        })}

        {first.x === last.x ? (
          <XLabel x={first.x} anchor="middle" text={axisLabel(first.scan.createdAt)} />
        ) : (
          <>
            <XLabel x={first.x} anchor="start" text={axisLabel(first.scan.createdAt)} />
            <XLabel x={last.x} anchor="end" text={axisLabel(last.scan.createdAt)} />
          </>
        )}

        <path d={areaPath} fill={SERIES} fillOpacity={0.1} />
        <path
          d={linePath}
          fill="none"
          stroke={SERIES}
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />

        {current && (
          <line
            x1={current.x}
            x2={current.x}
            y1={box.top}
            y2={box.bottom}
            strokeWidth={1}
            className="stroke-slate-400"
            shapeRendering="crispEdges"
          />
        )}

        {points.map((point, index) =>
          allMarkers || index === lastIndex || index === active ? (
            <Marker key={point.scan.id} point={point} large={index === active} />
          ) : null,
        )}

        <text
          x={last.x + 10}
          y={last.y}
          dominantBaseline="middle"
          className="fill-slate-900 text-sm font-semibold tabular-nums"
        >
          {last.scan.score}
        </text>
      </svg>

      {current && <Tooltip point={current} host={host} chartWidth={width} />}

      <p aria-live="polite" className="sr-only">
        {announcement}
      </p>
    </div>
  );
}

/** A date under the plot. The first is anchored at its start and the last at its end, so
 * neither runs past the plot's edges. */
function XLabel({ x, anchor, text }: { x: number; anchor: "start" | "middle" | "end"; text: string }) {
  return (
    <text
      x={x}
      y={HEIGHT - 12}
      textAnchor={anchor}
      className="fill-slate-600 text-xs"
    >
      {text}
    </text>
  );
}

/** An 8px dot (10px when active) inside a 2px ring of the card's white. */
function Marker({ point, large }: { point: PlottedScan; large: boolean }) {
  const radius = large ? 5 : 4;
  return (
    <>
      <circle cx={point.x} cy={point.y} r={radius + 2} className="fill-white" />
      <circle cx={point.x} cy={point.y} r={radius} fill={SERIES} />
    </>
  );
}

/** Mirrors the live region for sighted readers, so it is hidden from assistive technology. */
function Tooltip({
  point,
  host,
  chartWidth,
}: {
  point: PlottedScan;
  host: string;
  chartWidth: number;
}) {
  const side =
    point.x < chartWidth / 2 ? { left: point.x + 12 } : { right: chartWidth - point.x + 12 };
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute z-10 w-max max-w-64 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm shadow-md"
      style={{ top: Math.max(0, point.y - 72), ...side }}
    >
      <p>
        <span className="text-lg font-semibold text-slate-900">{point.scan.score}</span>
        <span className="text-slate-600"> / 100</span>
      </p>
      <p className="text-slate-700">{formatTimestamp(point.scan.createdAt)}</p>
      <p className="truncate text-slate-600">{pageLabel(point.scan.url, host)}</p>
    </div>
  );
}
