import type { NextConfig } from "next";
import { FUND_TOOLS, STOCK_TOOLS } from "./lib/tools";

// The Flask JSON API. Requests to /api/* are proxied there, so the browser only ever talks to this app (no CORS).
// Locally `draupnir serve` on port 5001 (this app runs on 5000); on Vercel the backend's URL, which must be set: rewrites are fixed at build time, so a
// build without it would send /api to this machine's localhost (and changing it needs a rebuild).
const configured = process.env.DRAUPNIR_API_URL?.replace(/\/+$/, "");
if (!configured && process.env.VERCEL) {
  throw new Error("Set DRAUPNIR_API_URL to the backend's URL in the Vercel project's environment variables.");
}
const API_URL = configured || "http://127.0.0.1:5001";

// The site is public: no framing by other sites, no type guessing, no full addresses sent to SEC's or others' pages.
const SECURITY_HEADERS = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
  async redirects() {
    // a stock or fund without a page named: its first one
    return [
      { source: "/stock/:ticker", destination: `/stock/:ticker/${STOCK_TOOLS[0].slug}`, permanent: false },
      { source: "/fund/:ticker", destination: `/fund/:ticker/${FUND_TOOLS[0].slug}`, permanent: false },
      // the DCF and P/E pages became models of the Valuation page (its query, such as the period, is kept)
      { source: "/stock/:ticker/dcf", destination: "/stock/:ticker/valuation?model=dcf", permanent: false },
      { source: "/stock/:ticker/pe", destination: "/stock/:ticker/valuation?model=pe", permanent: false },
    ];
  },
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
