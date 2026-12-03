import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { historyPath, hostFromParam, reportPath } from "./paths.ts";

describe("reportPath and historyPath", () => {
  it("build the app's paths", () => {
    assert.equal(reportPath("3f1c9a52"), "/reports/3f1c9a52");
    assert.equal(historyPath("example.com"), "/sites/example.com");
  });

  it("keep each value inside one path segment", () => {
    assert.equal(reportPath("../admin?x=1"), "/reports/..%2Fadmin%3Fx%3D1");
    assert.equal(historyPath("2001:db8::1"), "/sites/2001%3Adb8%3A%3A1");
  });
});

describe("hostFromParam", () => {
  it("keeps a plain host as it is", () => {
    assert.equal(hostFromParam("example.com"), "example.com");
  });

  it("decodes a host that arrived percent-encoded", () => {
    assert.equal(hostFromParam("2001%3Adb8%3A%3A1"), "2001:db8::1");
    assert.equal(hostFromParam(historyPath("2001:db8::1").slice("/sites/".length)), "2001:db8::1");
  });

  it("keeps a malformed encoding as it is instead of throwing", () => {
    assert.equal(hostFromParam("bad%E0%A4%A"), "bad%E0%A4%A");
  });
});
