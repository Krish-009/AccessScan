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
 * A scanned page's address where the host is already on screen: just the path and query
 * when the origin is plain `https://{host}`, otherwise the whole URL, so that an http://
 * page or another port is never shown as if it were the https one.
 */
export function pageLabel(url: string, host: string): string {
  try {
    const parsed = new URL(url);
    if (parsed.origin === `https://${host}`) return `${parsed.pathname}${parsed.search}`;
  } catch {
    // Not a URL at all: show it as the API sent it.
  }
  return url;
}
