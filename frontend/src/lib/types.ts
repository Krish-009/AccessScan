// The report as the front end uses it. parse.ts builds these from the API's JSON
// (backend/src/accessscan/models.py), so the rest of the app never sees unchecked data.

/** Most severe first: the order issues are listed in. */
export const SEVERITIES = ["critical", "serious", "moderate", "minor"] as const;

export type Severity = (typeof SEVERITIES)[number];

export interface Issue {
  ruleId: string;
  /** WCAG success criterion, e.g. "1.1.1". Null for a best-practice rule. */
  wcag: string | null;
  /** The criterion's "Understanding WCAG 2.2" page, when the API knows it. */
  wcagUrl: string | null;
  severity: Severity;
  message: string;
  /** Offending HTML from the scanned page. Untrusted: render it only as text. */
  snippet: string;
  fix: string;
}

export interface ScanReport {
  id: string;
  /** Without its query string, which can hold a secret: reports are public (D55). */
  url: string;
  /** The scanned URL had a query string, so this may not be the only page at `url`. */
  queryHidden: boolean;
  host: string;
  /** 0–100. */
  score: number;
  durationMs: number;
  /** ISO 8601 timestamp. */
  createdAt: string;
  issues: Issue[];
}

/** One scan in a site's history: enough to plot it and to link to its report. */
export interface HistoryEntry {
  id: string;
  url: string;
  queryHidden: boolean;
  /** 0–100. */
  score: number;
  /** ISO 8601 timestamp. */
  createdAt: string;
}

export interface SiteHistory {
  host: string;
  /** Newest first, as the API sends them. */
  scans: HistoryEntry[];
}
