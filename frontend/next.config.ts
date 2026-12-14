import type { NextConfig } from "next";

// The Flask JSON API. Requests to /api/* are proxied there, so the browser only ever talks to this app (no CORS).
// Locally `draupnir serve`; on Vercel the backend's URL, which must be set: rewrites are fixed at build time, so a
// build without it would send /api to this machine's localhost (and changing it needs a rebuild).
const configured = process.env.DRAUPNIR_API_URL?.replace(/\/+$/, "");
if (!configured && process.env.VERCEL) {
  throw new Error("Set DRAUPNIR_API_URL to the backend's URL in the Vercel project's environment variables.");
}
const API_URL = configured || "http://127.0.0.1:5000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
  },
  experimental: {
    // A company's first load fetches it from SEC: ~3 s, up to ~30 s with several share classes (BRK.B).
    // The proxy's default 30 s would cut those off. This applies to `next dev` / `next start` only: on Vercel the
    // platform's own proxy and the backend function's maximum duration set the limits.
    proxyTimeout: 300_000,
  },
};

export default nextConfig;
