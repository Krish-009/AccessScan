import { NextResponse, type NextRequest } from "next/server";

import { apiBaseUrl } from "@/lib/api";
import { contentSecurityPolicy, createNonce } from "@/lib/csp";

/** Gives every page its own Content-Security-Policy, with a nonce used only once (D48). */
export function proxy(request: NextRequest): NextResponse {
  const policy = contentSecurityPolicy({
    nonce: createNonce(),
    apiUrl: apiBaseUrl(),
    development: process.env.NODE_ENV === "development",
  });
  // Next.js reads the nonce from the request's policy and puts it on each script it renders.
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  // The browser enforces the copy on the response.
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  // Everything but static files. Next's guide also skips prefetches, but a browser can show
  // a prefetched page to the user, and that page would then have no policy at all.
  matcher: ["/((?!_next/static|_next/image|icon.svg).*)"],
};
