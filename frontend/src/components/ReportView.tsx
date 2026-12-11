import Link from "next/link";
import { useEffect, useRef } from "react";

import { formatTimestamp } from "@/lib/format";
import { historyPath, reportPath } from "@/lib/paths";
import {
  countBySeverity,
  formatDuration,
  groupBySeverity,
  pluralize,
  scoreBand,
  severityLabel,
  type ScoreTone,
} from "@/lib/report";
import { SEVERITIES, type Issue, type ScanReport, type Severity } from "@/lib/types";
import { isWebUrl } from "@/lib/url";

import { CopyLinkButton } from "./CopyLinkButton";

// Text and background pairs all have a contrast ratio of at least 4.5:1. Colour is never
// the only signal: every badge also says its severity or band in words.
const SEVERITY_STYLES: Record<Severity, string> = {
  critical: "border-red-200 bg-red-50 text-red-800",
  serious: "border-orange-200 bg-orange-50 text-orange-800",
  moderate: "border-amber-200 bg-amber-50 text-amber-900",
  minor: "border-slate-200 bg-slate-100 text-slate-700",
};

const SCORE_STYLES: Record<ScoreTone, { text: string; bar: string; badge: string }> = {
  good: { text: "text-green-800", bar: "bg-green-700", badge: "bg-green-50 text-green-800" },
  fair: { text: "text-amber-900", bar: "bg-amber-600", badge: "bg-amber-50 text-amber-900" },
  poor: { text: "text-red-800", bar: "bg-red-700", badge: "bg-red-50 text-red-800" },
};

export function ReportView({ report, focusHeading }: { report: ScanReport; focusHeading: boolean }) {
  const headingRef = useRef<HTMLHeadingElement>(null);

  // After a scan the form that had focus is gone: move focus to the report's heading so
  // keyboard and screen reader users start reading from the top.
  useEffect(() => {
    if (focusHeading) headingRef.current?.focus();
  }, [focusHeading]);

  useEffect(() => {
    document.title = `Report for ${report.host} · AccessScan`;
  }, [report.host]);

  const groups = groupBySeverity(report.issues);

  return (
    <article aria-labelledby="report-heading" className="space-y-10">
      <header className="space-y-2">
        <h1
          id="report-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-3xl font-bold tracking-tight break-words"
        >
          Report for {report.host}
        </h1>
        <p className="break-all text-slate-700">
          {isWebUrl(report.url) ? (
            <a
              href={report.url}
              rel="noopener noreferrer nofollow"
              className="text-blue-800 underline underline-offset-2 hover:text-blue-900"
            >
              {report.url}
            </a>
          ) : (
            report.url
          )}
        </p>
        {report.queryHidden && (
          <p className="text-sm text-slate-600">
            The scanned address had a query string (the part after a “?”). It’s hidden because
            reports are public, so this link may open a different page.
          </p>
        )}
        <p className="text-sm text-slate-600">
          Scanned <time dateTime={report.createdAt}>{formatTimestamp(report.createdAt)}</time>{" "}
          in {formatDuration(report.durationMs)}
        </p>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 pt-2">
          <Link
            href={historyPath(report.host)}
            className="text-blue-800 underline underline-offset-2 hover:text-blue-900"
          >
            Score history for {report.host}
          </Link>
          <CopyLinkButton path={reportPath(report.id)} label="Copy link to this report" />
        </div>
      </header>

      <ScoreSummary report={report} />

      <section aria-labelledby="issues-heading" className="space-y-6">
        <h2 id="issues-heading" className="text-2xl font-semibold">
          Issues ({report.issues.length})
        </h2>
        {groups.length === 0 ? (
          <p className="rounded-lg border border-green-200 bg-green-50 p-4 text-green-900">
            None of the 12 automated checks found a problem. Automated checks catch only some
            issues, so test the page with a keyboard and a screen reader too.
          </p>
        ) : (
          groups.map((group) => (
            <section
              key={group.severity}
              aria-labelledby={`${group.severity}-heading`}
              className="space-y-3"
            >
              <h3 id={`${group.severity}-heading`} className="flex items-center gap-2 text-xl font-semibold">
                {severityLabel(group.severity)}{" "}
                <span className="text-base font-normal text-slate-600">
                  ({pluralize(group.issues.length, "issue")})
                </span>
              </h3>
              <ol className="space-y-4">
                {group.issues.map((issue, index) => (
                  <IssueCard key={`${issue.ruleId}-${index}`} issue={issue} />
                ))}
              </ol>
            </section>
          ))
        )}
      </section>

      <p>
        <Link
          href="/"
          className="inline-block rounded-md bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800"
        >
          Scan another page
        </Link>
      </p>
    </article>
  );
}

function ScoreSummary({ report }: { report: ScanReport }) {
  const band = scoreBand(report.score);
  const styles = SCORE_STYLES[band.tone];
  const counts = countBySeverity(report.issues);
  return (
    <section
      aria-labelledby="score-heading"
      className="grid gap-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm sm:grid-cols-[auto_1fr] sm:items-center"
    >
      <div className="space-y-2">
        <h2 id="score-heading" className="text-sm font-semibold tracking-wide text-slate-600 uppercase">
          Score
        </h2>
        <p className="flex items-baseline gap-1">
          <span className={`text-5xl font-bold tabular-nums ${styles.text}`}>{report.score}</span>
          <span className="text-lg text-slate-600">/ 100</span>
        </p>
        <p>
          <span className={`rounded px-2 py-0.5 text-sm font-semibold ${styles.badge}`}>
            {band.label}
          </span>
        </p>
        <div aria-hidden="true" className="h-2 w-40 overflow-hidden rounded-full bg-slate-200">
          <div className={`h-full ${styles.bar}`} style={{ width: `${report.score}%` }} />
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {SEVERITIES.map((severity) => (
          <div key={severity} className={`rounded-md border p-3 ${SEVERITY_STYLES[severity]}`}>
            <dt className="text-sm font-medium">{severityLabel(severity)}</dt>
            <dd className="text-2xl font-bold tabular-nums">{counts[severity]}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function IssueCard({ issue }: { issue: Issue }) {
  return (
    <li className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="space-y-1">
        <h4 className="font-semibold">{issue.message}</h4>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600">
          <span className={`rounded border px-2 py-0.5 font-semibold ${SEVERITY_STYLES[issue.severity]}`}>
            {severityLabel(issue.severity)}
          </span>
          <span>
            Rule <code className="font-mono">{issue.ruleId}</code>
          </span>
          {issue.wcag === null ? (
            <span>Best practice</span>
          ) : issue.wcagUrl === null ? (
            <span>WCAG {issue.wcag}</span>
          ) : (
            <a
              href={issue.wcagUrl}
              rel="noopener noreferrer"
              className="text-blue-800 underline underline-offset-2 hover:text-blue-900"
            >
              Understanding WCAG {issue.wcag}
            </a>
          )}
        </p>
      </div>
      <div className="space-y-1">
        <p className="text-sm font-semibold text-slate-700">Offending HTML</p>
        {/* Markup from the scanned page, rendered as text: React escapes it (D42). */}
        <pre className="rounded-md bg-slate-900 p-3 text-sm whitespace-pre-wrap break-all text-slate-50">
          <code>{issue.snippet}</code>
        </pre>
      </div>
      <div className="space-y-1">
        <p className="text-sm font-semibold text-slate-700">How to fix</p>
        <p className="text-slate-800">{issue.fix}</p>
      </div>
    </li>
  );
}
