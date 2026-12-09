// Runs axe-core on saved copies of web pages in a local headless Edge or Chrome, for
// scripts/compare_axe.py (D45).
//
//   node run-axe.mjs <manifest.json> <results.json> [--browser <path>]
//
// The manifest is [{"url": "...", "file": "page.html"}, ...]. Each page is served to the
// browser from its saved file at its real URL and loaded with JavaScript off, so axe-core
// sees the bytes AccessScan scanned rather than a page rebuilt by scripts (and <noscript>
// content parsed as markup, as AccessScan's parser sees it). Stylesheets still load,
// because axe-core uses them to decide what is visible. Everything else the page asks for
// (scripts, images, fonts, frames) is refused, which also keeps traffic to the sites low.
//
// The browser is driven over the Chrome DevTools Protocol with Node's built-in WebSocket,
// so axe-core is the only dependency and no browser is downloaded.

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
export const AXE_VERSION = require("axe-core/package.json").version;

const PAGE_TIMEOUT_MS = 45_000; // one page, load and audit
const LOAD_TIMEOUT_MS = 20_000; // a stylesheet that never finishes must not stall the run
const LAUNCH_TIMEOUT_MS = 15_000;
// A fixed desktop viewport: responsive CSS hides different things at different widths,
// and axe-core skips what is hidden, so its results depend on the size.
export const VIEWPORT = { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false };

// Experimental in axe-core, so off by default; it is the nearest counterpart to rule 12.
export const AXE_OPTIONS = {
  resultTypes: ["violations", "incomplete"],
  rules: { "td-has-header": { enabled: true } },
};

export const BROWSER_CANDIDATES = [
  String.raw`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`,
  String.raw`C:\Program Files\Microsoft\Edge\Application\msedge.exe`,
  String.raw`C:\Program Files\Google\Chrome\Application\chrome.exe`,
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/microsoft-edge",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
];

/** The browser to use: `--browser` if given, else the first installed candidate. */
export function pickBrowser(requested, exists = existsSync) {
  if (requested) {
    if (!exists(requested)) throw new Error(`No browser at ${requested}`);
    return requested;
  }
  const found = BROWSER_CANDIDATES.find((path) => exists(path));
  if (!found) throw new Error("No Edge or Chrome found; pass --browser <path>.");
  return found;
}

/** Two URLs name the same document if they differ at most in the fragment. */
export function sameDocument(a, b) {
  const strip = (url) => {
    const parsed = new URL(url);
    parsed.hash = "";
    return parsed.href;
  };
  try {
    return strip(a) === strip(b);
  } catch {
    return false;
  }
}

/**
 * What to do with a request the page makes: "serve" the saved copy (the page itself, once),
 * "continue" to the network (stylesheets), or "fail" (everything else).
 */
export function decide(resourceType, requestUrl, pageUrl, alreadyServed) {
  if (resourceType === "Document" && !alreadyServed && sameDocument(requestUrl, pageUrl)) {
    return "serve";
  }
  return resourceType === "Stylesheet" ? "continue" : "fail";
}

/** Keep what the comparison needs from an axe result, and a few examples of each finding. */
export function brief(result) {
  return {
    id: result.id,
    impact: result.impact ?? null,
    nodes: result.nodes.length,
    targets: result.nodes.slice(0, 5).map((node) => node.target.flat().join(" ")),
    html: result.nodes.slice(0, 3).map((node) => node.html.slice(0, 200)),
  };
}

// Runs inside the page, after axe-core has been injected. `brief` travels as source text.
const RUN_AXE = `(async () => {
  const brief = ${brief.toString()};
  const results = await axe.run(document, ${JSON.stringify(AXE_OPTIONS)});
  return {
    viewport: { width: innerWidth, height: innerHeight },
    violations: results.violations.map(brief),
    incomplete: results.incomplete.map(brief),
    passes: results.passes.map((r) => r.id),
    inapplicable: results.inapplicable.map((r) => r.id),
  };
})()`;

/** A minimal DevTools Protocol client: one browser connection, flat sessions. */
class CDP {
  #ws;
  #nextId = 1;
  #pending = new Map();
  #listeners = new Set();

  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, { once: true });
      ws.addEventListener("error", () => reject(new Error(`Cannot connect to ${url}`)), {
        once: true,
      });
    });
    return new CDP(ws);
  }

  constructor(ws) {
    this.#ws = ws;
    this.closed = new Promise((resolve) => ws.addEventListener("close", resolve, { once: true }));
    ws.addEventListener("message", (event) => this.#receive(JSON.parse(event.data)));
    ws.addEventListener("close", () => {
      for (const { reject } of this.#pending.values()) reject(new Error("Browser went away"));
      this.#pending.clear();
    });
  }

  send(method, params = {}, sessionId = undefined) {
    const id = this.#nextId++;
    this.#ws.send(JSON.stringify({ id, method, params, sessionId }));
    return new Promise((resolve, reject) => this.#pending.set(id, { resolve, reject, method }));
  }

  on(listener) {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  }

  close() {
    this.#ws.close();
  }

  #receive(message) {
    if (message.id === undefined) {
      for (const listener of this.#listeners) listener(message);
      return;
    }
    const pending = this.#pending.get(message.id);
    if (!pending) return;
    this.#pending.delete(message.id);
    if (message.error) pending.reject(new Error(`${pending.method}: ${message.error.message}`));
    else pending.resolve(message.result);
  }
}

async function launch(browserPath) {
  const profile = mkdtempSync(join(tmpdir(), "accessscan-axe-"));
  const child = spawn(
    browserPath,
    [
      "--headless=new",
      "--remote-debugging-port=0", // the browser picks a free port and writes it below
      `--user-data-dir=${profile}`, // a throwaway profile: no cookies, history or extensions
      // Connect directly, as AccessScan's fetcher does. On Windows, proxy auto-detection
      // otherwise stalls a fresh profile's first request for about 20 s.
      "--no-proxy-server",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--disable-sync",
      "--mute-audio",
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  const portFile = join(profile, "DevToolsActivePort");
  const deadline = Date.now() + LAUNCH_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (existsSync(portFile)) {
      const [port, path] = readFileSync(portFile, "utf8").split("\n").map((s) => s.trim());
      if (port && path) {
        const cdp = await CDP.connect(`ws://127.0.0.1:${port}${path}`);
        return { cdp, child, profile };
      }
    }
    await delay(100);
  }
  child.kill();
  throw new Error(`${browserPath} did not open its DevTools port in time`);
}

async function shutdown({ cdp, child, profile }) {
  cdp.send("Browser.close").catch(() => {}); // the browser may hang up before it answers
  // The process spawned may be a launcher that has already exited, so the closed
  // connection, not the child's exit, is the sign the browser is going.
  await Promise.race([cdp.closed, idle(5_000)]);
  cdp.close();
  if (child.exitCode === null) child.kill();
  // Its helper processes can hold the profile for a moment after that. A leftover temp
  // folder is not worth failing a finished run over, so give up after 10 s with a warning.
  for (let attempt = 1; ; attempt++) {
    try {
      rmSync(profile, { recursive: true, force: true });
      return;
    } catch (error) {
      if (attempt === 20) {
        console.error(`run-axe: could not remove ${profile}: ${error.code ?? error.message}`);
        return;
      }
      await delay(500);
    }
  }
}

async function auditPage(cdp, axeSource, page) {
  const body = readFileSync(page.file).toString("base64");
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  const send = (method, params) => cdp.send(method, params, sessionId);

  let served = false;
  let markLoaded;
  const loaded = new Promise((resolve) => (markLoaded = resolve));
  const stopListening = cdp.on((message) => {
    if (message.sessionId !== sessionId) return;
    if (message.method === "Page.loadEventFired") markLoaded();
    if (message.method !== "Fetch.requestPaused") return;
    const { requestId, request, resourceType } = message.params;
    const action = decide(resourceType, request.url, page.url, served);
    let reply;
    if (action === "serve") {
      served = true;
      reply = send("Fetch.fulfillRequest", {
        requestId,
        responseCode: 200,
        // compare_axe.py writes the decoded page as UTF-8; the header beats any <meta charset>.
        responseHeaders: [{ name: "Content-Type", value: "text/html; charset=utf-8" }],
        body,
      });
    } else if (action === "continue") {
      reply = send("Fetch.continueRequest", { requestId });
    } else {
      reply = send("Fetch.failRequest", { requestId, errorReason: "BlockedByClient" });
    }
    reply.catch(() => {}); // the tab may close first; nothing to do about it
  });

  try {
    await send("Page.enable");
    await send("Emulation.setDeviceMetricsOverride", VIEWPORT);
    await send("Emulation.setScriptExecutionDisabled", { value: true });
    await send("Fetch.enable", { patterns: [{ urlPattern: "*" }] });
    const started = performance.now();
    await send("Page.navigate", { url: page.url });
    const loadEvent = await Promise.race([
      loaded.then(() => true),
      idle(LOAD_TIMEOUT_MS).then(() => false),
    ]);
    const loadMs = Math.round(performance.now() - started);
    if (!served) throw new Error("The browser never requested the page");

    // With scripting disabled, timers never fire, and axe.run waits on them. Turning it back
    // on after the load runs none of the page's scripts: inline ones were parsed while it
    // was off and are not run retroactively, and external ones were never fetched.
    await send("Emulation.setScriptExecutionDisabled", { value: false });
    const inject = await send("Runtime.evaluate", { expression: axeSource });
    if (inject.exceptionDetails) throw new Error(`Injecting axe-core: ${describe(inject)}`);
    const axeStarted = performance.now();
    const run = await send("Runtime.evaluate", {
      expression: RUN_AXE,
      awaitPromise: true,
      returnByValue: true,
    });
    if (run.exceptionDetails) throw new Error(`axe.run: ${describe(run)}`);
    const axeMs = Math.round(performance.now() - axeStarted);
    // loadEvent false: the load event had not fired after LOAD_TIMEOUT_MS (a stylesheet
    // still loading, say); axe-core then ran on the document as it stood.
    return { ...run.result.value, timing: { loadEvent, loadMs, axeMs } };
  } finally {
    stopListening();
    await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
  }
}

function describe(evaluation) {
  const details = evaluation.exceptionDetails;
  return details.exception?.description ?? details.text;
}

/** A delay that loses a race without keeping Node alive until it runs out. */
function idle(ms) {
  return delay(ms, undefined, { ref: false });
}

function withTimeout(promise, ms, what) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${what} took over ${ms / 1000} s`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

export function parseArgs(argv) {
  const positional = [];
  let browser = null;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--browser") browser = argv[++i] ?? null;
    else positional.push(argv[i]);
  }
  if (positional.length !== 2 || (argv.includes("--browser") && !browser)) {
    throw new Error("usage: node run-axe.mjs <manifest.json> <results.json> [--browser <path>]");
  }
  return { manifest: positional[0], output: positional[1], browser };
}

async function main(argv) {
  const args = parseArgs(argv);
  const pages = JSON.parse(readFileSync(args.manifest, "utf8"));
  const browserPath = pickBrowser(args.browser);
  const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
  const browser = await launch(browserPath);
  try {
    const { product } = await browser.cdp.send("Browser.getVersion");
    const results = [];
    for (const [index, page] of pages.entries()) {
      let result;
      try {
        const audit = await withTimeout(
          auditPage(browser.cdp, axeSource, page),
          PAGE_TIMEOUT_MS,
          page.url,
        );
        result = { url: page.url, ok: true, ...audit };
      } catch (error) {
        result = { url: page.url, ok: false, error: error.message };
      }
      results.push(result);
      const outcome = result.ok ? `${result.violations.length} rules violated` : result.error;
      console.error(`[${index + 1}/${pages.length}] axe ${page.url}: ${outcome}`);
    }
    const record = {
      axeVersion: AXE_VERSION,
      browser: product,
      options: AXE_OPTIONS,
      pages: results,
    };
    writeFileSync(args.output, JSON.stringify(record, null, 2));
  } finally {
    await shutdown(browser);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(`run-axe: ${error.message}`);
    process.exitCode = 1;
  });
}
