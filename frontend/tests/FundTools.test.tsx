import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Breakdown from "@/app/components/fund/Breakdown";
import FundShell from "@/app/components/fund/FundShell";
import Risk from "@/app/components/fund/Risk";
import { answers } from "./answers";

const FUND = { kind: "stock", holdings: null, summary: null, bond: null, expected: null, profile: null, profile_note: "none",
               quote: { error: "no price" }, premium: null, capm: null };
const METRICS = { annual_return: 0.1, volatility: 0.15, sharpe: 0.5, sortino: 0.7, max_drawdown: 0.2,
                  beta: { raw: 1.1, adjusted: 1.07, months: 60, first: "2021-12-31", last: "2026-12-18", market: "SPY" },
                  alpha: 0.01, treynor: 0.06, correlation: 0.9, tracking_error: 0.04, information_ratio: 0.2, var_95: 0.07, r_squared: 0.81 };
const cells = (name: string) => Array.from(screen.getByText(name).closest("tr")!.cells).map((cell) => cell.textContent);

describe("fund pages", () => {
  it("opens a sector onto the industries of the largest holdings", async () => {
    answers({ "fund?": FUND, "fund/breakdown?ticker=vti": {
      sectors: [
        { name: "Information Technology", weight: 0.6, funds: [], industries: [
          { name: "Semiconductors", weight: 0.4, holdings: [["NVDA", 0.4]] }, { name: "Other holdings", weight: 0.2, holdings: [] }] },
        { name: "Utilities", weight: 0.4, industries: [], funds: [] },
      ],
      market: [["Utilities", 0.02]], as_of: "2026-09-30", largest: 25, largest_weight: 0.5, placed_weight: 0.4 } });
    render(<FundShell ticker="vti"><Breakdown /></FundShell>);
    fireEvent.click(await screen.findByRole("button", { name: "Information Technology" }));
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Information Technology 60.0% of the fund");
    expect(screen.getByRole("rowheader", { name: "Semiconductors" }).closest("tr")!.textContent).toContain("NVDA 40.0%");
    expect(screen.getByText("among the 25 largest holdings", { exact: false }).textContent).toContain("(50.0% of the fund)");
    fireEvent.click(screen.getByRole("button", { name: "Back to sectors" }));
    expect(screen.queryByRole("button", { name: "Utilities" })).toBeNull(); // none of the largest holdings is in it
  });

  it("shows the fund's risk beside the market's", async () => {
    answers({ "fund?": FUND, "fund/risk?ticker=vti": { portfolio_metrics: METRICS, market_metrics: { ...METRICS, volatility: 0.12 },
      months: 60, first: "2021-12-31", last: "2026-12-18", risk_free: 0.035, excluded: [] } });
    render(<FundShell ticker="vti"><Risk /></FundShell>);
    await screen.findByText("Volatility");
    expect(cells("Volatility").slice(0, 3)).toEqual(["Volatility", "15.0%", "12.0%"]);
    expect(screen.getAllByRole("columnheader", { name: "Fund" })).toHaveLength(2);
    expect(cells("Value at risk (95%, monthly)")[3]).toContain("on $10,000.00, $700.00");
  });

  it("says why there are no risk measures", async () => {
    answers({ "fund?": FUND, "fund/risk": [404, { error: "No risk measures for NEW: 5 months of prices" }] });
    render(<FundShell ticker="new"><Risk /></FundShell>);
    expect((await screen.findByRole("alert")).textContent).toContain("No risk measures for NEW");
  });
});
