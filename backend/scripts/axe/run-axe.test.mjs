// The runner's pure helpers. The browser half is exercised by running compare_axe.py.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  AXE_OPTIONS,
  BROWSER_CANDIDATES,
  brief,
  decide,
  parseArgs,
  pickBrowser,
  sameDocument,
} from "./run-axe.mjs";

const PAGE = "https://site.example/news/index.html";

test("sameDocument ignores only the fragment", () => {
  assert.equal(sameDocument(PAGE, `${PAGE}#main`), true);
  assert.equal(sameDocument("https://SITE.example/news/index.html", PAGE), true);
  assert.equal(sameDocument(PAGE, "https://site.example/news/"), false);
  assert.equal(sameDocument(PAGE, `${PAGE}?page=2`), false);
  assert.equal(sameDocument("not a url", PAGE), false);
});

test("decide serves the page itself once, from the saved copy", () => {
  assert.equal(decide("Document", PAGE, PAGE, false), "serve");
  // A second request for a document is a frame (or a reload): never the saved copy.
  assert.equal(decide("Document", PAGE, PAGE, true), "fail");
  assert.equal(decide("Document", "https://ads.example/frame", PAGE, false), "fail");
});

test("decide lets stylesheets through and refuses everything else", () => {
  assert.equal(decide("Stylesheet", "https://cdn.example/site.css", PAGE, true), "continue");
  for (const type of ["Script", "Image", "Font", "Media", "XHR", "Fetch", "Other"]) {
    assert.equal(decide(type, "https://cdn.example/x", PAGE, true), "fail", type);
  }
});

test("pickBrowser takes --browser when it exists, else the first installed candidate", () => {
  assert.equal(pickBrowser("/opt/edge", (path) => path === "/opt/edge"), "/opt/edge");
  assert.throws(() => pickBrowser("/opt/missing", () => false), /No browser at \/opt\/missing/);
  const second = BROWSER_CANDIDATES[1];
  assert.equal(pickBrowser(null, (path) => path === second), second);
  assert.throws(() => pickBrowser(null, () => false), /pass --browser/);
});

test("brief keeps counts and a few examples, and flattens shadow DOM targets", () => {
  const nodes = Array.from({ length: 7 }, (_, i) => ({
    target: i === 0 ? [["#host", "button"]] : [`#n${i}`],
    html: `<img src="${i}.png">`.padEnd(300, " "),
  }));
  const result = brief({ id: "image-alt", impact: "critical", nodes, tags: ["wcag2a"] });

  assert.equal(result.id, "image-alt");
  assert.equal(result.impact, "critical");
  assert.equal(result.nodes, 7);
  assert.deepEqual(result.targets, ["#host button", "#n1", "#n2", "#n3", "#n4"]);
  assert.equal(result.html.length, 3);
  assert.equal(result.html[0].length, 200);
  assert.equal(brief({ id: "x", nodes: [] }).impact, null);
});

test("parseArgs reads two paths and an optional --browser", () => {
  assert.deepEqual(parseArgs(["in.json", "out.json"]), {
    manifest: "in.json",
    output: "out.json",
    browser: null,
  });
  assert.deepEqual(parseArgs(["--browser", "/b", "in.json", "out.json"]).browser, "/b");
  assert.throws(() => parseArgs(["in.json"]), /usage/);
  assert.throws(() => parseArgs(["in.json", "out.json", "--browser"]), /usage/);
});

test("axe runs with the experimental table rule switched on", () => {
  assert.deepEqual(AXE_OPTIONS.rules, { "td-has-header": { enabled: true } });
});
