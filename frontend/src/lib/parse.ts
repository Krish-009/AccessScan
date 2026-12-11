import {
  SEVERITIES,
  type HistoryEntry,
  type Issue,
  type ScanReport,
  type Severity,
  type SiteHistory,
} from "./types.ts";

/** The only links the report renders from API data point here (D42). */
const WCAG_DOCS_PREFIX = "https://www.w3.org/WAI/";

/** The API sent JSON that does not match the report contract. */
export class ResponseShapeError extends Error {
  override name = "ResponseShapeError";
}

type JsonObject = Record<string, unknown>;

function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function requireObject(value: unknown, what: string): JsonObject {
  if (!isObject(value)) throw new ResponseShapeError(`${what} should be an object`);
  return value;
}

function text(obj: JsonObject, key: string): string {
  const value = obj[key];
  if (typeof value !== "string") throw new ResponseShapeError(`${key} should be a string`);
  return value;
}

function optionalText(obj: JsonObject, key: string): string | null {
  const value = obj[key];
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") throw new ResponseShapeError(`${key} should be a string or null`);
  return value;
}

function integer(obj: JsonObject, key: string, min: number, max: number): number {
  const value = obj[key];
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) {
    throw new ResponseShapeError(`${key} should be an integer from ${min} to ${max}`);
  }
  return value;
}

function flag(obj: JsonObject, key: string): boolean {
  const value = obj[key];
  if (typeof value !== "boolean") throw new ResponseShapeError(`${key} should be true or false`);
  return value;
}

function timestamp(obj: JsonObject, key: string): string {
  const value = text(obj, key);
  if (Number.isNaN(Date.parse(value))) throw new ResponseShapeError(`${key} should be a timestamp`);
  return value;
}

function isSeverity(value: unknown): value is Severity {
  return (SEVERITIES as readonly unknown[]).includes(value);
}

/** Keeps a documentation link only if it points at the W3C's WAI pages. */
function docsUrl(value: string | null): string | null {
  return value !== null && value.startsWith(WCAG_DOCS_PREFIX) ? value : null;
}

export function parseIssue(value: unknown): Issue {
  const obj = requireObject(value, "issue");
  const severity = obj.severity;
  if (!isSeverity(severity)) throw new ResponseShapeError(`unknown severity ${String(severity)}`);
  return {
    ruleId: text(obj, "rule_id"),
    wcag: optionalText(obj, "wcag"),
    wcagUrl: docsUrl(optionalText(obj, "wcag_url")),
    severity,
    message: text(obj, "message"),
    snippet: text(obj, "snippet"),
    fix: text(obj, "fix"),
  };
}

/** Checks the body of `POST /scans` or `GET /scans/{id}`; throws ResponseShapeError. */
export function parseReport(value: unknown): ScanReport {
  const obj = requireObject(value, "report");
  const issues = obj.issues;
  if (!Array.isArray(issues)) throw new ResponseShapeError("issues should be a list");
  return {
    id: text(obj, "id"),
    url: text(obj, "url"),
    queryHidden: flag(obj, "query_hidden"),
    host: text(obj, "host"),
    score: integer(obj, "score", 0, 100),
    durationMs: integer(obj, "duration_ms", 0, Number.MAX_SAFE_INTEGER),
    createdAt: timestamp(obj, "created_at"),
    issues: issues.map(parseIssue),
  };
}

export function parseHistoryEntry(value: unknown): HistoryEntry {
  const obj = requireObject(value, "history entry");
  return {
    id: text(obj, "id"),
    url: text(obj, "url"),
    queryHidden: flag(obj, "query_hidden"),
    score: integer(obj, "score", 0, 100),
    createdAt: timestamp(obj, "created_at"),
  };
}

/** Checks the body of `GET /sites/{host}/history`, keeping its order; throws ResponseShapeError. */
export function parseHistory(value: unknown): SiteHistory {
  const obj = requireObject(value, "history");
  const scans = obj.scans;
  if (!Array.isArray(scans)) throw new ResponseShapeError("scans should be a list");
  return { host: text(obj, "host"), scans: scans.map(parseHistoryEntry) };
}
