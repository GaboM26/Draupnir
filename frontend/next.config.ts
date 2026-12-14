import type { NextConfig } from "next";

// The Flask JSON API. Requests to /api/* are proxied there, so the browser only ever talks to this app (no CORS).
// Locally `draupnir serve`; when deployed, the backend's URL.
const API_URL = process.env.DRAUPNIR_API_URL ?? "http://127.0.0.1:5000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
  },
  experimental: {
    // A company's first load fetches it from SEC: ~3 s, up to ~30 s with several share classes (BRK.B).
    // The proxy's default 30 s would cut those off.
    proxyTimeout: 300_000,
  },
};

export default nextConfig;
