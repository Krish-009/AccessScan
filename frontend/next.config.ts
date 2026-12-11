import type { NextConfig } from "next";

import { apiBaseUrl } from "./src/lib/api.ts";
import { apiOrigin } from "./src/lib/csp.ts";

// Stops the build if NEXT_PUBLIC_API_BASE_URL is not a URL. Left to run time, every page
// would fail instead, because the Content-Security-Policy names the API's origin.
apiOrigin(apiBaseUrl());

// Response headers for every page. The app shows HTML snippets taken from scanned pages,
// always as text (React escapes them), never as markup (D42). The Content-Security-Policy
// is different in every response, so src/proxy.ts sets it (D48).
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
