import { describe, expect, it } from "vitest";
import { NAV_ITEMS, navHref } from "@/lib/nav";

const item = (label: string) => NAV_ITEMS.find((entry) => entry.label === label)!;

describe("navHref", () => {
  it("keeps the loaded company and period on the pages that use them", () => {
    const current = new URLSearchParams("ticker=ko&period=2026Q3&other=x");
    expect(navHref(item("Statements"), current)).toBe("/?ticker=ko&period=2026Q3");
    expect(navHref(item("Tickers"), current)).toBe("/tickers");
  });

  it("is the bare page when no company is loaded", () => {
    expect(navHref(item("Statements"), new URLSearchParams())).toBe("/");
  });
});
