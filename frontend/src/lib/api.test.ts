import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import { ApiError, apiBaseUrl, createScan, getHistory, getScan, parseRetryAfter } from "./api.ts";
import { apiHistory, apiReport } from "./test-data.ts";

interface Call {
  url: string;
  init: RequestInit | undefined;
}

/** A fetch that records its calls and answers with `answer` (or throws it). */
function fakeFetch(answer: Response | Error, calls: Call[] = []): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), init });
    if (answer instanceof Error) throw answer;
    return answer;
  }) as typeof fetch;
}

const BASE = "https://api.test";

async function apiErrorFrom(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    assert.ok(error instanceof ApiError, `expected ApiError, got ${String(error)}`);
    return error;
  }
  assert.fail("expected the call to fail");
}

function scanWith(answer: Response | Error) {
  return createScan("https://example.com/", { baseUrl: BASE, fetch: fakeFetch(answer) });
}

describe("createScan", () => {
  it("POSTs the URL as JSON and returns the parsed report", async () => {
    const calls: Call[] = [];
    const report = await createScan("https://example.com/", {
      baseUrl: BASE,
      fetch: fakeFetch(Response.json(apiReport()), calls),
    });
    assert.equal(report.host, "example.com");
    assert.equal(report.durationMs, 431);
    assert.equal(calls.length, 1);
    assert.equal(calls[0]?.url, "https://api.test/scans");
    assert.equal(calls[0]?.init?.method, "POST");
    assert.equal(calls[0]?.init?.body, JSON.stringify({ url: "https://example.com/" }));
    assert.deepEqual(calls[0]?.init?.headers, {
      "Content-Type": "application/json",
      Accept: "application/json",
    });
  });

  it("shows the API's message for a blocked URL (400)", async () => {
    const detail = "Blocked: example.com resolves to a private address.";
    const error = await apiErrorFrom(scanWith(Response.json({ detail }, { status: 400 })));
    assert.equal(error.kind, "rejected");
    assert.equal(error.status, 400);
    assert.equal(error.message, detail);
  });

  it("reads FastAPI's validation errors (422)", async () => {
    const body = {
      detail: [
        { loc: ["body", "url"], msg: "String should have at most 2048 characters", type: "x" },
      ],
    };
    const error = await apiErrorFrom(scanWith(Response.json(body, { status: 422 })));
    assert.equal(error.kind, "invalid");
    assert.equal(
      error.message,
      "That URL was not accepted: String should have at most 2048 characters",
    );
  });

  it("reports how long to wait when rate-limited (429)", async () => {
    const response = Response.json(
      { detail: "Too many scans. Try again in 37 seconds." },
      { status: 429, headers: { "Retry-After": "37" } },
    );
    const error = await apiErrorFrom(scanWith(response));
    assert.equal(error.kind, "rate-limited");
    assert.equal(error.retryAfterSeconds, 37);
    assert.match(error.message, /Try again in 37 seconds/);
  });

  it("still explains a 429 without a readable Retry-After", async () => {
    const error = await apiErrorFrom(scanWith(new Response("", { status: 429 })));
    assert.equal(error.kind, "rate-limited");
    assert.equal(error.retryAfterSeconds, null);
    assert.match(error.message, /Wait a minute/);
  });

  it("does not show a server's internal error text (500)", async () => {
    const error = await apiErrorFrom(
      scanWith(Response.json({ detail: "psycopg.OperationalError: ..." }, { status: 500 })),
    );
    assert.equal(error.kind, "server");
    assert.equal(error.status, 500);
    assert.doesNotMatch(error.message, /psycopg/);
  });

  it("falls back to a generic message for a 400 that is not JSON", async () => {
    const error = await apiErrorFrom(scanWith(new Response("Bad gateway", { status: 400 })));
    assert.equal(error.kind, "rejected");
    assert.equal(error.message, "That page could not be scanned.");
  });

  it("reports a network failure as unreachable", async () => {
    const error = await apiErrorFrom(scanWith(new TypeError("Failed to fetch")));
    assert.equal(error.kind, "unreachable");
    assert.equal(error.status, null);
  });

  it("rejects a 200 whose body is not a report", async () => {
    let error = await apiErrorFrom(scanWith(Response.json({ hello: "world" })));
    assert.equal(error.kind, "bad-response");
    error = await apiErrorFrom(scanWith(new Response("<html>", { status: 200 })));
    assert.equal(error.kind, "bad-response");
  });

  it("lets an abort through instead of turning it into an error message", async () => {
    const controller = new AbortController();
    controller.abort();
    await assert.rejects(
      createScan("https://example.com/", {
        baseUrl: BASE,
        signal: controller.signal,
        fetch: fakeFetch(new DOMException("aborted", "AbortError")),
      }),
      (error: unknown) => error instanceof DOMException && error.name === "AbortError",
    );
  });
});

describe("getScan", () => {
  it("GETs the report by id, encoding the id", async () => {
    const calls: Call[] = [];
    const report = await getScan("a/b", {
      baseUrl: BASE,
      fetch: fakeFetch(Response.json(apiReport()), calls),
    });
    assert.equal(report.score, 72);
    assert.equal(calls[0]?.url, "https://api.test/scans/a%2Fb");
    assert.equal(calls[0]?.init?.method, undefined);
  });

  it("reports a missing report (404) and a malformed id (422) as not found", async () => {
    for (const status of [404, 422]) {
      const error = await apiErrorFrom(
        getScan("nope", {
          baseUrl: BASE,
          fetch: fakeFetch(Response.json({ detail: "x" }, { status })),
        }),
      );
      assert.equal(error.kind, "not-found", String(status));
      assert.equal(error.message, "There is no report at this address.");
    }
  });
});

describe("getHistory", () => {
  it("GETs the site's history by host, encoding the host", async () => {
    const calls: Call[] = [];
    const history = await getHistory("a/b?c", {
      baseUrl: BASE,
      fetch: fakeFetch(Response.json(apiHistory()), calls),
    });
    assert.equal(history.host, "example.com");
    assert.deepEqual(
      history.scans.map((scan) => scan.score),
      [72, 58],
    );
    assert.equal(calls[0]?.url, "https://api.test/sites/a%2Fb%3Fc/history?limit=50");
    assert.equal(calls[0]?.init?.method, undefined);
    assert.deepEqual(calls[0]?.init?.headers, { Accept: "application/json" });
  });

  it("reports a site with no scans (404) and an over-long host (422) as not found", async () => {
    for (const status of [404, 422]) {
      const error = await apiErrorFrom(
        getHistory("example.org", {
          baseUrl: BASE,
          fetch: fakeFetch(Response.json({ detail: "x" }, { status })),
        }),
      );
      assert.equal(error.kind, "not-found", String(status));
      assert.equal(error.status, status);
      assert.equal(error.message, "No scans have been recorded for this site.");
    }
  });

  it("rejects a 200 whose body is not a history", async () => {
    const error = await apiErrorFrom(
      getHistory("example.com", { baseUrl: BASE, fetch: fakeFetch(Response.json(apiReport())) }),
    );
    assert.equal(error.kind, "bad-response");
    assert.equal(error.message, "The AccessScan service sent a site history this page can't read.");
  });

  it("passes other failures through unchanged", async () => {
    const error = await apiErrorFrom(
      getHistory("example.com", {
        baseUrl: BASE,
        fetch: fakeFetch(new Response("boom", { status: 503 })),
      }),
    );
    assert.equal(error.kind, "server");
    assert.equal(error.status, 503);
  });
});

describe("parseRetryAfter", () => {
  it("reads delay-seconds", () => {
    assert.equal(parseRetryAfter("37"), 37);
    assert.equal(parseRetryAfter(" 0 "), 0);
  });

  it("reads an HTTP date relative to now", () => {
    const now = Date.parse("2026-12-02T21:00:00Z");
    assert.equal(parseRetryAfter("Wed, 02 Dec 2026 21:00:30 GMT", now), 30);
    assert.equal(parseRetryAfter("Wed, 02 Dec 2026 20:59:00 GMT", now), 0);
  });

  it("returns null for a missing or unreadable header", () => {
    assert.equal(parseRetryAfter(null), null);
    assert.equal(parseRetryAfter("soon"), null);
    assert.equal(parseRetryAfter("-5"), null);
  });
});

describe("apiBaseUrl", () => {
  let saved: string | undefined;
  beforeEach(() => {
    saved = process.env.NEXT_PUBLIC_API_BASE_URL;
  });
  afterEach(() => {
    if (saved === undefined) delete process.env.NEXT_PUBLIC_API_BASE_URL;
    else process.env.NEXT_PUBLIC_API_BASE_URL = saved;
  });

  it("defaults to the local API", () => {
    delete process.env.NEXT_PUBLIC_API_BASE_URL;
    assert.equal(apiBaseUrl(), "http://localhost:8000");
    process.env.NEXT_PUBLIC_API_BASE_URL = "  ";
    assert.equal(apiBaseUrl(), "http://localhost:8000");
  });

  it("uses the configured URL without a trailing slash", () => {
    process.env.NEXT_PUBLIC_API_BASE_URL = "https://api.accessscan.dev/";
    assert.equal(apiBaseUrl(), "https://api.accessscan.dev");
  });
});
