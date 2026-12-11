import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { apiOrigin, contentSecurityPolicy, createNonce } from "./csp.ts";

const API = "https://api.example.com";

/** The policy as a map from directive to its sources. */
function policy(options: Partial<Parameters<typeof contentSecurityPolicy>[0]> = {}) {
  const text = contentSecurityPolicy({ nonce: "abc123", apiUrl: API, ...options });
  return new Map(
    text.split("; ").map((directive) => {
      const [name = "", ...sources] = directive.split(" ");
      return [name, sources] as const;
    }),
  );
}

describe("contentSecurityPolicy", () => {
  it("runs only scripts that carry the nonce, and what they load", () => {
    assert.deepEqual(policy().get("script-src"), ["'self'", "'nonce-abc123'", "'strict-dynamic'"]);
  });

  it("allows no inline script, inline style or eval in production", () => {
    const text = contentSecurityPolicy({ nonce: "abc123", apiUrl: API });
    assert.doesNotMatch(text, /unsafe-/);
  });

  it("lets pages connect to the API and nowhere else", () => {
    assert.deepEqual(policy().get("connect-src"), ["'self'", API]);
  });

  it("falls back to this site only", () => {
    assert.deepEqual(policy().get("default-src"), ["'self'"]);
    assert.deepEqual(policy().get("img-src"), ["'self'"]);
    assert.deepEqual(policy().get("style-src"), ["'self'"]);
  });

  it("forbids plugins, framing, <base> and forms sent elsewhere", () => {
    assert.deepEqual(policy().get("object-src"), ["'none'"]);
    assert.deepEqual(policy().get("frame-ancestors"), ["'none'"]);
    assert.deepEqual(policy().get("base-uri"), ["'none'"]);
    assert.deepEqual(policy().get("form-action"), ["'self'"]);
  });

  it("loosens scripts and styles, and nothing else, for next dev", () => {
    const production = policy();
    const development = policy({ development: true });
    assert.ok(development.get("script-src")?.includes("'unsafe-eval'"));
    assert.ok(development.get("style-src")?.includes("'unsafe-inline'"));
    for (const [name, sources] of production) {
      if (name === "script-src" || name === "style-src") continue;
      assert.deepEqual(development.get(name), sources, name);
    }
    // Inline scripts still need the nonce in development, so a missing one shows up there.
    assert.ok(!development.get("script-src")?.includes("'unsafe-inline'"));
  });

  it("fits on one header line", () => {
    assert.doesNotMatch(contentSecurityPolicy({ nonce: createNonce(), apiUrl: API }), /[\r\n]/);
  });
});

describe("apiOrigin", () => {
  it("drops the path and a trailing slash", () => {
    assert.equal(apiOrigin("https://api.example.com/"), API);
    assert.equal(apiOrigin("https://api.example.com/v1"), API);
  });

  it("keeps a port", () => {
    assert.equal(apiOrigin("http://localhost:8000"), "http://localhost:8000");
  });

  it("rejects anything that is not an http(s) URL, naming the variable and the value", () => {
    // Without its scheme, "localhost:8000" parses as a URL whose scheme is "localhost".
    for (const bad of ["api.example.com", "localhost:8000", "", "ftp://api.example.com"]) {
      assert.throws(
        () => apiOrigin(bad),
        (error: Error) =>
          error.message.includes("NEXT_PUBLIC_API_BASE_URL") &&
          error.message.includes(JSON.stringify(bad)),
        bad,
      );
    }
  });

  it("cannot be used to add a directive or a source", () => {
    // A URL's origin never contains a space or a semicolon.
    assert.throws(() => apiOrigin("https://api.example.com; script-src *"));
    assert.equal(apiOrigin("https://api.example.com/; script-src *"), API);
  });
});

describe("createNonce", () => {
  it("is 128 random bits in base64, the form a CSP nonce must have", () => {
    const nonce = createNonce();
    assert.match(nonce, /^[A-Za-z0-9+/]{22}==$/);
    assert.equal(atob(nonce).length, 16);
  });

  it("is different every time", () => {
    assert.equal(new Set(Array.from({ length: 1000 }, createNonce)).size, 1000);
  });
});
