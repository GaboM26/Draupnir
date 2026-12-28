// The analysis pages of a stock and of a fund: the sub-navigation is built from these lists. To add one, add it here
// and give its component in app/<kind>/[ticker]/[tool]/page.tsx.
import type { Company, FundPage } from "./types";

export interface Tool<Subject> {
  slug: string;
  label: string;
  utility?: boolean; // listed under Utils instead of in the menu itself
  appliesTo?: (subject: Subject) => boolean; // left out: every stock or fund
}

const CORRELATION = { slug: "correlation", label: "Correlation", utility: true };

export const STOCK_TOOLS: Tool<Company>[] = [
  { slug: "statements", label: "Statements" },
  { slug: "ratios", label: "Key ratios" },
  { slug: "financials", label: "Financials comparison", appliesTo: (company) => company.sector === "Financials" },
  { slug: "valuation", label: "Valuation" },
  { slug: "graham", label: "Graham rating" },
  { slug: "summary", label: "Graham comparison" },
  CORRELATION,
];

export const FUND_TOOLS: Tool<FundPage>[] = [
  { slug: "overview", label: "Overview" },
  { slug: "bonds", label: "Yield and duration", appliesTo: (fund) => fund.bond !== null },
  { slug: "holdings", label: "Holdings", appliesTo: (fund) => fund.summary !== null },
  { slug: "breakdown", label: "Breakdown", appliesTo: (fund) => fund.kind === "stock" },
  { slug: "risk", label: "Risk" },
  CORRELATION,
];

export type SecurityKind = "stock" | "fund";

/** A stock's or fund's page; without a tool, its first one. */
export function securityHref(kind: SecurityKind, ticker: string, tool?: string): string {
  const first = kind === "stock" ? STOCK_TOOLS[0].slug : FUND_TOOLS[0].slug;
  return `/${kind}/${encodeURIComponent(ticker.toLowerCase())}/${tool ?? first}`;
}

/** The ticker of a page's address, or null when it cannot be one. */
export function tickerParam(segment: string): string | null {
  return /^[a-z0-9][a-z0-9.-]{0,11}$/i.test(segment) ? segment.toLowerCase() : null;
}
