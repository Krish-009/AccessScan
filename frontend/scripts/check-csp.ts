// Checks that a running front end's pages work under their Content-Security-Policy (D48).
//
//   npm run check:csp -- http://localhost:3000
//
// The browser silently refuses a script without the right nonce, so a page that Next.js
// prerendered would load and then do nothing. No build or unit test would notice. CI runs
// this on the built app, and it works on a deployed one too.

export {}; // makes this file a module, which top-level await needs

const PAGES = ["/", "/reports/any-id", "/sites/example.com", "/no-such-page"];
const STARTUP_MS = 30_000;

/** Fetches a page, waiting for a server that is still starting. */
async function load(url: URL): Promise<{ policy: string; html: string }> {
  const deadline = Date.now() + STARTUP_MS;
  for (;;) {
    try {
      const response = await fetch(url);
      return {
        policy: response.headers.get("Content-Security-Policy") ?? "",
        html: await response.text(),
      };
    } catch (error) {
      if (Date.now() > deadline) throw error;
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }
}

/** The nonce the policy allows scripts to run with. */
function nonceOf(policy: string): string | undefined {
  return /script-src [^;]*'nonce-([^']+)'/.exec(policy)?.[1];
}

function problemsWith({ policy, html }: { policy: string; html: string }): string[] {
  const problems: string[] = [];
  const nonce = nonceOf(policy);
  if (!nonce) problems.push("the response has no policy with a script nonce");
  if (policy.includes("unsafe-")) problems.push(`the policy allows unsafe sources: ${policy}`);

  const scripts = html.match(/<script\b[^>]*>/g) ?? [];
  if (scripts.length === 0) problems.push("the page has no scripts");
  const refused = scripts.filter((tag) => !tag.includes(`nonce="${nonce}"`));
  if (refused.length > 0) {
    problems.push(`${refused.length} of ${scripts.length} scripts lack the nonce: ${refused[0]}`);
  }

  // An inline style is refused too, unless a script sets it.
  const styles = html.match(/<style\b|<[a-z][^>]*\sstyle="/g) ?? [];
  if (styles.length > 0) problems.push(`the page has ${styles.length} inline styles`);
  return problems;
}

const base = process.argv[2];
if (!base) {
  console.error("Usage: npm run check:csp -- <front end's URL>");
  process.exit(2);
}

let failed = false;
for (const path of PAGES) {
  const url = new URL(path, base);
  const first = await load(url);
  const second = await load(url);
  const problems = problemsWith(first);
  if (nonceOf(first.policy) === nonceOf(second.policy)) {
    problems.push("two requests got the same nonce");
  }
  console.log(`${problems.length === 0 ? "ok  " : "FAIL"} ${url.href}`);
  for (const problem of problems) console.log(`     ${problem}`);
  failed ||= problems.length > 0;
}
process.exit(failed ? 1 : 0);
