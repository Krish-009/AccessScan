import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { isWebUrl, normalizeUrl, pageLabel, URL_MAX_CHARS } from "./url.ts";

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

describe("isWebUrl", () => {
  it("accepts http and https URLs", () => {
    assert.equal(isWebUrl("https://example.com/"), true);
    assert.equal(isWebUrl("http://example.com/a?b"), true);
  });

  it("rejects any other scheme", () => {
    for (const url of ["javascript:alert(1)", "data:text/html,x", "//example.com/", "ftp://x/"]) {
      assert.equal(isWebUrl(url), false, url);
    }
  });
});

describe("pageLabel", () => {
  const label = (url: string, queryHidden = false) =>
    pageLabel({ url, queryHidden }, "example.com");

  it("shows the path of an https page on the host", () => {
    assert.equal(label("https://example.com/"), "/");
    assert.equal(label("https://example.com/a/b"), "/a/b");
  });

  it("says when a query string is hidden", () => {
    assert.equal(label("https://example.com/item", true), "/item (query string hidden)");
    assert.equal(
      label("http://example.com/item", true),
      "http://example.com/item (query string hidden)",
    );
  });

  it("shows the whole URL when the origin is anything else", () => {
    for (const url of [
      "http://example.com/a",
      "https://example.com:8443/a",
      "https://www.example.com/a",
    ]) {
      assert.equal(label(url), url);
    }
  });

  it("shows a value that is not a URL as it is", () => {
    assert.equal(label("not a url"), "not a url");
  });
});
