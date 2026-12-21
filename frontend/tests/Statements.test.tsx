import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Statements from "@/app/components/stock/Statements";
import StockShell from "@/app/components/stock/StockShell";
import { answers, company } from "./answers";
import { navigation } from "./navigation";

const page = { company: {}, ticker: "ko", basis: "annual", period: "2025", periods: [], quote: { error: "" },
               consensus: { error: "no estimates" }, tables: { IS: [], BS: [], CF: [] } };

function show(query: string) {
  navigation.query = query;
  const fetch = answers({ company: company("ko", "Consumer Staples"), statements: page });
  render(<StockShell ticker="ko"><Statements /></StockShell>);
  return fetch;
}
const requested = (fetch: ReturnType<typeof answers>) => fetch.mock.calls.map(([url]) => url).filter((url) => url.includes("statements"));

describe("Statements", () => {
  it("opens on the five years to the latest 10-K, with a switch to quarters", async () => {
    const fetch = show("");
    await screen.findAllByText("Not reported for these periods.");
    expect(requested(fetch)).toEqual(["/api/statements?ticker=ko&basis=annual&period=2025"]);
    expect(screen.getByRole("link", { name: "Yearly" }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("link", { name: "Quarterly" }).getAttribute("href")).toBe("?basis=quarterly");
    expect(screen.getByRole("link", { name: "Download CSV" }).getAttribute("href")).toContain("basis=annual&period=2025");
  });

  it("keeps the quarter other pages share apart from the year", async () => {
    const fetch = show("basis=quarterly&period=2025Q4&year=2022");
    await screen.findAllByText("Not reported for these periods.");
    expect(requested(fetch)).toEqual(["/api/statements?ticker=ko&basis=quarterly&period=2025Q4"]);
    expect(screen.getByRole("link", { name: "Yearly" }).getAttribute("href")).toBe("?period=2025Q4");
  });
});
