import { parseHistory, parseReport, ResponseShapeError } from "./parse.ts";
import type { ScanReport, SiteHistory } from "./types.ts";

/** What went wrong, in terms the UI acts on. */
export type ApiErrorKind =
  | "rejected" // 400: the URL is blocked or the page could not be fetched
  | "invalid" // 422: the request failed validation
  | "rate-limited" // 429: wait retryAfterSeconds
  | "not-found" // 404: no such report, or no scans of that site
  | "unreachable" // no HTTP response at all (API down, offline, CORS)
  | "server" // 5xx or another unexpected status
  | "bad-response"; // a 2xx whose body is not what was asked for

export class ApiError extends Error {
  override name = "ApiError";
  readonly kind: ApiErrorKind;
  readonly status: number | null;
  readonly retryAfterSeconds: number | null;

  constructor(
    kind: ApiErrorKind,
    message: string,
    options: { status?: number | null; retryAfterSeconds?: number | null; cause?: unknown } = {},
  ) {
    super(message, { cause: options.cause });
    this.kind = kind;
    this.status = options.status ?? null;
    this.retryAfterSeconds = options.retryAfterSeconds ?? null;
  }
}

export interface ApiOptions {
  /** Defaults to apiBaseUrl(). */
  baseUrl?: string;
  /** Defaults to the global fetch; tests pass a fake. */
  fetch?: typeof fetch;
  signal?: AbortSignal;
}

const DEFAULT_API_BASE_URL = "http://localhost:8000";

/** NEXT_PUBLIC_API_BASE_URL, inlined by Next.js at build time, without a trailing slash. */
export function apiBaseUrl(): string {
  // Written out in full: Next.js only inlines `process.env.NEXT_PUBLIC_*` spelled literally.
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
}

/** `POST /scans`: scans the page (or returns the cached report) and resolves to the report. */
export async function createScan(url: string, options: ApiOptions = {}): Promise<ScanReport> {
  const response = await send(
    "/scans",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ url }),
    },
    options,
  );
  return readBody(response, parseReport, "a report");
}

/** `GET /scans/{id}`: a saved report. A malformed id is reported as not found. */
export async function getScan(id: string, options: ApiOptions = {}): Promise<ScanReport> {
  return asNotFound("There is no report at this address.", async () => {
    const response = await send(
      `/scans/${encodeURIComponent(id)}`,
      { headers: { Accept: "application/json" } },
      options,
    );
    return readBody(response, parseReport, "a report");
  });
}

/** How many scans the history page asks for: the API's default, sent explicitly. */
export const HISTORY_LIMIT = 50;

/**
 * `GET /sites/{host}/history`: the site's latest HISTORY_LIMIT scans, newest first. A site
 * that was never scanned, or a host too long to be one, is reported as not found.
 */
export async function getHistory(host: string, options: ApiOptions = {}): Promise<SiteHistory> {
  return asNotFound("No scans have been recorded for this site.", async () => {
    const response = await send(
      `/sites/${encodeURIComponent(host)}/history?limit=${HISTORY_LIMIT}`,
      { headers: { Accept: "application/json" } },
      options,
    );
    return readBody(response, parseHistory, "a site history");
  });
}

/**
 * Runs a GET whose 404 or 422 both mean "nothing here": the address came from a link or the
 * location bar, so a malformed one is no different from a missing one to the reader.
 */
async function asNotFound<T>(message: string, request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    if (error instanceof ApiError && (error.kind === "not-found" || error.kind === "invalid")) {
      throw new ApiError("not-found", message, { status: error.status, cause: error });
    }
    throw error;
  }
}

/**
 * Seconds to wait from a Retry-After header: delay-seconds or an HTTP date. Null when the
 * header is missing or unreadable.
 */
export function parseRetryAfter(value: string | null, now: number = Date.now()): number | null {
  if (value === null) return null;
  const trimmed = value.trim();
  if (/^\d+$/.test(trimmed)) return Number.parseInt(trimmed, 10);
  // An HTTP date always names a day or month. Without this check V8's lenient Date.parse
  // would read "-5" as a year.
  if (!/[a-z]/i.test(trimmed)) return null;
  const date = Date.parse(trimmed);
  if (Number.isNaN(date)) return null;
  return Math.max(0, Math.ceil((date - now) / 1000));
}

async function send(path: string, init: RequestInit, options: ApiOptions): Promise<Response> {
  const doFetch = options.fetch ?? fetch;
  let response: Response;
  try {
    response = await doFetch(`${options.baseUrl ?? apiBaseUrl()}${path}`, {
      ...init,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (cause) {
    // A caller that aborted does not want an error message; let it see the abort.
    if (options.signal?.aborted) throw cause;
    throw new ApiError(
      "unreachable",
      "Could not reach the AccessScan service. Check your connection and try again.",
      { cause },
    );
  }
  if (!response.ok) throw await errorFor(response);
  return response;
}

/** FastAPI's `detail`: a string from our handlers, or a list of validation errors. */
async function readDetail(response: Response): Promise<string | null> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return null;
  }
  if (typeof body !== "object" || body === null) return null;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim() !== "") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item: unknown) =>
        typeof item === "object" && item !== null ? (item as { msg?: unknown }).msg : undefined,
      )
      .filter((msg): msg is string => typeof msg === "string" && msg !== "");
    if (messages.length > 0) return messages.join("; ");
  }
  return null;
}

async function errorFor(response: Response): Promise<ApiError> {
  const status = response.status;
  if (status === 429) {
    const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));
    const message =
      retryAfterSeconds === null
        ? "Too many scans from your network. Wait a minute, then try again."
        : `Too many scans from your network. Try again in ${retryAfterSeconds} seconds.`;
    return new ApiError("rate-limited", message, { status, retryAfterSeconds });
  }
  const detail = await readDetail(response);
  switch (status) {
    case 400:
      return new ApiError("rejected", detail ?? "That page could not be scanned.", { status });
    case 404:
      return new ApiError("not-found", detail ?? "Not found.", { status });
    case 422:
      return new ApiError(
        "invalid",
        detail ? `That URL was not accepted: ${detail}` : "That URL was not accepted.",
        { status },
      );
    default:
      return new ApiError(
        "server",
        `The AccessScan service had a problem (HTTP ${status}). Try again later.`,
        { status },
      );
  }
}

/** Parses a 2xx body; `what` names it in the error, e.g. "a report". */
async function readBody<T>(
  response: Response,
  parse: (value: unknown) => T,
  what: string,
): Promise<T> {
  try {
    return parse(await response.json());
  } catch (cause) {
    if (cause instanceof SyntaxError || cause instanceof ResponseShapeError) {
      throw new ApiError("bad-response", `The AccessScan service sent ${what} this page can't read.`, {
        status: response.status,
        cause,
      });
    }
    throw cause;
  }
}
