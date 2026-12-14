// Navigation configuration. Pages are added here as they move to this app.

export interface NavItem {
  label: string;
  href: string;
  keeps: ("ticker" | "period")[]; // query parameters carried over, also by pages that do not use them, so the
  // company stays loaded when moving through them
}

export const NAV_ITEMS: NavItem[] = [
  { label: "Statements", href: "/", keeps: ["ticker", "period"] },
  { label: "Tickers", href: "/tickers", keeps: ["ticker", "period"] },
];

/** A nav link that keeps the loaded company (and period) when moving between pages. */
export function navHref(item: NavItem, current: URLSearchParams): string {
  const params = new URLSearchParams();
  for (const key of item.keeps) {
    const value = current.get(key);
    if (value) params.set(key, value);
  }
  const query = params.toString();
  return query ? `${item.href}?${query}` : item.href;
}
