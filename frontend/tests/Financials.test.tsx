import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Financials from "@/app/components/stock/Financials";
import StockShell from "@/app/components/stock/StockShell";
import { comparisonRows, peerMedian } from "@/lib/comparison";
import type { FinancialsColumn, Ratio } from "@/lib/types";
import { answers, company } from "./answers";

const measure = (name: string, value: number | null, kind: string, missing = ""): Ratio => ({
  name, value, kind, missing, formula: "", benchmark: "", meets: null, literature: "",
});
const column = (ticker: string, leverage: number, loss: number | null = 1e9, end = "2026-09-30"): FinancialsColumn => ({
  ticker, name: ticker.toUpperCase(), fiscal_period: "2026Q3", period_end: end,
  groups: [{ name: "Financials", ratios: [measure("Leverage", leverage, "x"), measure("Loss", loss, "$m", loss === null ? "not filed" : "")] }],
});

function show(pages: Record<string, unknown>) {
  answers({ company: company("jpm", "Financials"), "financials/peers": { name: "Large US", tickers: ["c", "v", "bac", "wfc"], outside_median: ["v"] }, ...pages });
  render(<StockShell ticker="jpm"><Financials /></StockShell>);
}
const cells = async (name: string) =>
  within((await screen.findByText(name)).closest("tr")!).getAllByRole("cell").map((cell) => cell.textContent);

describe("Financials", () => {
  it("sets the company beside its peers with their median", async () => {
    show({ "financials?ticker=jpm": column("jpm", 13.7), "financials?ticker=c": column("c", 12.5, 1e9, "2025-12-31"),
           "financials?ticker=v": column("v", 3, null), "financials?ticker=bac": column("bac", 11.6),
           "financials?ticker=wfc": column("wfc", 12.8) });
    expect(await screen.findByText(/older figures than the/)).toBeTruthy(); // Citigroup's last filing in SEC's feed
    expect(await cells("Leverage")).toEqual(["13.7x", "12.5x", "3.0x", "11.6x", "12.8x", "12.5x"]);
    expect(await cells("Loss")).toEqual(["$1,000 m", "$1,000 m", "n/a", "$1,000 m", "$1,000 m", "—"]);
    expect(screen.getByText("V Loss: not filed")).toBeTruthy();
  });

  it("still compares the others when one company fails", async () => {
    show({ "financials?ticker=jpm": column("jpm", 13.7), "financials?ticker=c": [404, { error: "No price for C." }],
           "financials?ticker=v": column("v", 3), "financials?ticker=bac": column("bac", 11.6),
           "financials?ticker=wfc": column("wfc", 12.8) });
    expect((await screen.findByRole("alert")).textContent).toContain("C: No price for C.");
    expect((await cells("Leverage"))[0]).toBe("13.7x");
  });

  it("compares whatever groups of measures the API sends", () => {
    const valued = { ...column("jpm", 10), groups: [...column("jpm", 10).groups, { name: "Valuation", ratios: [measure("P/B", 2, "x")] }] };
    expect(comparisonRows([valued, column("c", 12)]).map((row) => `${row.group} ${row.name}`)).toEqual([
      "Financials Leverage", "Financials Loss", "Valuation P/B"]);
  });

  it("takes the middle of an even number of peers, and no median of two", () => {
    const [leverage] = comparisonRows([column("a", 1), column("b", 2), column("c", 4), column("d", 9)]);
    expect(peerMedian(leverage, ["a", "b", "c", "d"])).toBe(3);
    expect(peerMedian(leverage, ["a", "b"])).toBeNull();
  });
});
