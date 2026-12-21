import { vi } from "vitest";

/** Answer each API address (longest match first) with a body, or [status, body]. */
export function answers(pages: Record<string, unknown>) {
  const fetch = vi.fn(async (url: string) => {
    const found = Object.keys(pages).filter((path) => url.startsWith(`/api/${path}`)).sort((a, b) => b.length - a.length)[0];
    if (found === undefined) throw new TypeError(`no answer for ${url}`);
    const page = pages[found];
    const [status, body] = Array.isArray(page) && typeof page[0] === "number" ? page : [200, page];
    return new Response(JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

export const company = (ticker: string, sector: string) => ({
  company: { cik_id: 1, ticker, name: `${ticker.toUpperCase()} INC`, ein: null, sic: 1, sic_description: "SOMETHING", sector },
  ticker, latest_period: "2026Q3", latest_year: "2025", quote: { price: 70.12, date: "2026-12-12" },
});
