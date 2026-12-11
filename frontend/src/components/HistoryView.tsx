import Link from "next/link";
import { useEffect } from "react";

import { HISTORY_LIMIT } from "@/lib/api";
import { formatDate, formatTimestamp } from "@/lib/format";
import { summarizeScores } from "@/lib/history";
import { reportPath } from "@/lib/paths";
import { scoreBand } from "@/lib/report";
import type { SiteHistory } from "@/lib/types";
import { pageLabel } from "@/lib/url";

import { ScoreChart } from "./ScoreChart";

export function HistoryView({ history }: { history: SiteHistory }) {
  useEffect(() => {
    document.title = `History for ${history.host} · AccessScan`;
  }, [history.host]);

  const { scans } = history;

  return (
    <article aria-labelledby="history-heading" className="space-y-10">
      <header className="space-y-2">
        <h1 id="history-heading" className="text-3xl font-bold tracking-tight break-words">
          History for {history.host}
        </h1>
        <p id="history-summary" className="text-slate-700">
          {summarizeScores(scans, formatDate)}
        </p>
      </header>

      {/* One scan is a number, not a trend: the summary and the table say it all. */}
      {scans.length >= 2 && (
        <section
          aria-labelledby="chart-heading"
          className="space-y-3 rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
        >
          <h2 id="chart-heading" className="text-xl font-semibold">
            Score over time
          </h2>
          <ScoreChart
            host={history.host}
            scans={scans}
            labelledBy="chart-heading"
            describedBy="history-summary"
          />
          <p className="text-sm text-slate-600">
            Point at the chart, or focus it and press the arrow keys, to read each scan. The
            table below lists them all.
          </p>
        </section>
      )}

      {scans.length > 0 && (
        <section aria-labelledby="scans-heading" className="space-y-3">
          <h2 id="scans-heading" className="text-2xl font-semibold">
            Scans ({scans.length})
          </h2>
          <table aria-labelledby="scans-heading" className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-slate-300 text-sm text-slate-600">
                <th scope="col" className="py-2 pr-4 font-semibold">
                  Scanned
                </th>
                <th scope="col" className="py-2 pr-4 font-semibold">
                  Page
                </th>
                <th scope="col" className="py-2 text-right font-semibold">
                  Score
                </th>
              </tr>
            </thead>
            <tbody>
              {scans.map((scan) => (
                <tr key={scan.id} className="border-b border-slate-200 align-top">
                  <th scope="row" className="py-3 pr-4 font-normal">
                    {/* The date names the link: "View report" fifty times would not. */}
                    <Link
                      href={reportPath(scan.id)}
                      className="text-blue-800 underline underline-offset-2 hover:text-blue-900"
                    >
                      <time dateTime={scan.createdAt}>{formatTimestamp(scan.createdAt)}</time>
                    </Link>
                  </th>
                  <td className="py-3 pr-4 break-all text-slate-700">
                    {pageLabel(scan, history.host)}
                  </td>
                  <td className="py-3 text-right whitespace-nowrap">
                    <span className="font-semibold tabular-nums">{scan.score}</span>{" "}
                    <span className="block text-sm text-slate-600 sm:inline">
                      {scoreBand(scan.score).label}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {scans.some((scan) => scan.queryHidden) && (
            <p className="text-sm text-slate-600">
              “Query string hidden” means the address had more after a “?”. AccessScan doesn’t
              save that part, because it can be private. Scans of the same address may be of
              different pages.
            </p>
          )}
          {scans.length >= HISTORY_LIMIT && (
            <p className="text-sm text-slate-600">
              Only the {HISTORY_LIMIT} most recent scans are shown.
            </p>
          )}
        </section>
      )}

      <p>
        <Link
          href="/"
          className="inline-block rounded-md bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800"
        >
          Scan a page
        </Link>
      </p>
    </article>
  );
}
