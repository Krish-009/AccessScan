import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { normalizeUrl, URL_MAX_CHARS } from "./url.ts";

function accepted(input: string): string {
  const result = normalizeUrl(input);
  assert.ok(result.ok, `expected ${JSON.stringify(input)} to be accepted`);
  return result.url;
}

function rejected(input: string): string {
  const result = normalizeUrl(input);
  assert.ok(!result.ok, `expected ${JSON.stringify(input)} to be rejected`);
  return result.message;
}

describe("normalizeUrl", () => {
  it("adds https:// when no scheme is given", () => {
    assert.equal(accepted("example.com"), "https://example.com/");
    assert.equal(accepted("www.example.com/about?x=1"), "https://www.example.com/about?x=1");
  });

  it("keeps an http or https URL, normalized", () => {
    assert.equal(accepted("http://example.com"), "http://example.com/");
    assert.equal(accepted("HTTPS://Example.COM/Path"), "https://example.com/Path");
  });

  it("trims surrounding whitespace", () => {
    assert.equal(accepted("  example.com \n"), "https://example.com/");
  });

  it("treats host:port as a host, not as a scheme", () => {
    assert.equal(accepted("localhost:8080"), "https://localhost:8080/");
  });

  it("leaves security decisions to the API", () => {
    // Private addresses and credentials are the API's to refuse, with its own message.
    assert.equal(accepted("http://127.0.0.1/"), "http://127.0.0.1/");
    assert.equal(accepted("https://user:pass@example.com/"), "https://user:pass@example.com/");
  });

  it("rejects empty input", () => {
    assert.match(rejected(""), /Enter the address/);
    assert.match(rejected("   "), /Enter the address/);
  });

  it("rejects text that is not a web address", () => {
    assert.match(rejected("not a url"), /doesn't look like a web address/);
    assert.match(rejected("https://"), /doesn't look like a web address/);
  });

  it("rejects schemes other than http and https", () => {
    assert.match(rejected("ftp://example.com/file"), /Only http/);
    assert.match(rejected("file:///etc/passwd"), /Only http/);
  });

  it("does not let javascript: through", () => {
    // No "//", so it is read as a host and fails to parse.
    assert.ok(!normalizeUrl("javascript:alert(1)").ok);
  });

  it("enforces the API's length limit", () => {
    const base = "https://example.com/";
    assert.equal(accepted(base + "a".repeat(URL_MAX_CHARS - base.length)).length, URL_MAX_CHARS);
    assert.match(rejected(base + "a".repeat(URL_MAX_CHARS - base.length + 1)), /too long/);
  });
});
