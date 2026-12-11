/**
 * The Content-Security-Policy sent with every page (D48).
 *
 * The app shows HTML taken from arbitrary websites. React escapes it (D42), so it is only
 * ever text. This policy is the second line of defence: if an escaping bug ever let some of
 * that HTML through as markup, the browser would still refuse to run a script in it, load
 * anything from another site, or send data anywhere but the API.
 */

/**
 * The origin of the API's base URL, for connect-src. Throws if it is not an http(s) URL:
 * next.config.ts calls this, so a typo fails the build instead of every page.
 */
export function apiOrigin(apiUrl: string): string {
  let url: URL | null = null;
  try {
    url = new URL(apiUrl);
  } catch {
    // Reported below, with the same message as a URL of the wrong kind.
  }
  if (url === null || (url.protocol !== "http:" && url.protocol !== "https:")) {
    throw new Error(
      `NEXT_PUBLIC_API_BASE_URL must be a full URL such as https://api.example.com, not ${JSON.stringify(apiUrl)}.`,
    );
  }
  return url.origin;
}

/** A random value, different for every response, that marks the scripts we put in the page. */
export function createNonce(): string {
  return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
}

export function contentSecurityPolicy({
  nonce,
  apiUrl,
  development = false,
}: {
  nonce: string;
  /** The API's base URL. */
  apiUrl: string;
  /** `next dev` needs eval, for React's stack traces, and inline styles, for its overlay. */
  development?: boolean;
}): string {
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    // 'strict-dynamic' lets a script that has the nonce load Next.js's other chunks, and
    // makes the browser ignore 'self', which is there for browsers too old to know it.
    "script-src": [
      "'self'",
      `'nonce-${nonce}'`,
      "'strict-dynamic'",
      ...(development ? ["'unsafe-eval'"] : []),
    ],
    // Tailwind's CSS is a file. React sets `style` props through the DOM, which is allowed.
    "style-src": ["'self'", ...(development ? ["'unsafe-inline'"] : [])],
    "img-src": ["'self'"],
    "connect-src": ["'self'", apiOrigin(apiUrl)],
    "object-src": ["'none'"],
    "base-uri": ["'none'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  return Object.entries(directives)
    .map(([name, sources]) => [name, ...sources].join(" "))
    .join("; ");
}
