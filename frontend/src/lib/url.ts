/** Same limit as the API's ScanRequest.url (backend models.URL_MAX_CHARS). */
export const URL_MAX_CHARS = 2048;

export type NormalizedUrl = { ok: true; url: string } | { ok: false; message: string };

// "scheme://". A bare "host:port" must not count: `new URL("localhost:8080")` would read
// "localhost" as the scheme.
const HAS_SCHEME = /^[a-z][a-z\d+.-]*:\/\//i;

/**
 * Turns what a person typed into the URL to send, or a message saying what is wrong.
 * "example.com" becomes "https://example.com/". The API still makes every security
 * decision (scheme, port, credentials, private addresses); this only catches typos early.
 */
export function normalizeUrl(input: string): NormalizedUrl {
  const trimmed = input.trim();
  if (trimmed === "") {
    return { ok: false, message: "Enter the address of a web page, like example.com." };
  }
  const candidate = HAS_SCHEME.test(trimmed) ? trimmed : `https://${trimmed}`;
  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return {
      ok: false,
      message: "That doesn't look like a web address. Try something like https://example.com.",
    };
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, message: "Only http:// and https:// addresses can be scanned." };
  }
  if (parsed.href.length > URL_MAX_CHARS) {
    return {
      ok: false,
      message: `That address is too long. The limit is ${URL_MAX_CHARS} characters.`,
    };
  }
  return { ok: true, url: parsed.href };
}

/** A scanned URL from the API is rendered as a link only if it is http(s). */
export function isWebUrl(url: string): boolean {
  return url.startsWith("https://") || url.startsWith("http://");
}

/**
 * A scanned page's address where the host is already on screen: just the path when the
 * origin is plain `https://{host}`, otherwise the whole URL, so that an http:// page or
 * another port is never shown as if it were the https one. It says when a query string was
 * hidden, so that /item?id=1 and /item?id=2 don't look like one page (D55).
 */
export function pageLabel(page: { url: string; queryHidden: boolean }, host: string): string {
  let label = page.url;
  try {
    const parsed = new URL(page.url);
    if (parsed.origin === `https://${host}`) label = parsed.pathname;
  } catch {
    // Not a URL at all: show it as the API sent it.
  }
  return page.queryHidden ? `${label} (query string hidden)` : label;
}
