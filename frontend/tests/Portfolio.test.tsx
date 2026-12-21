import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import Calculator from "@/app/compounding/Calculator";
import Portfolio from "@/app/portfolio/Portfolio";
import type { PortfolioMetrics, PortfolioPage, Position } from "@/lib/types";

const position = (symbol: string | null, value: number, extra: Partial<Position> = {}): Position => ({
  symbol, description: symbol ?? "Money market", quantity: symbol ? 10 : null, price: symbol ? value / 10 : null, value,
  cost_basis: symbol ? value - 100 : null, is_cash: symbol === null, gain: symbol ? 100 : null,
  gain_rate: symbol ? 100 / (value - 100) : null, ...extra,
});

const metrics: PortfolioMetrics = {
  annual_return: 0.1, volatility: 0.15, sharpe: 0.5, sortino: 0.7, max_drawdown: 0.2,
  beta: { raw: 1.1, adjusted: 1.07, months: 60, market: "SPY" }, alpha: 0.01, treynor: 0.05, correlation: 0.9,
  tracking_error: 0.05, information_ratio: 0.2, var_95: 0.06, r_squared: 0.81,
};

const PAGE: PortfolioPage = {
  filename: "positions.csv",
  report: {
    portfolio: {
      positions: [], as_of: "2026-12-06", value: 10_000, cost_basis: 9_800, gain: 200, gain_rate: 200 / 9_800,
      skipped: [position("-AAA270115C300", 500)],
    },
    holdings: [
      { position: position("AAA", 6_000), weight: 0.6, is_fund: false, beta: { raw: 1.2, adjusted: 1.13, months: 60, market: "SPY" }, risk_share: 0.7 },
      { position: position("SPY", 3_000), weight: 0.3, is_fund: true, beta: { error: "under 36 months" }, risk_share: 0.3 },
      { position: position(null, 1_000), weight: 0.1, is_fund: false, beta: null, risk_share: null },
    ],
    cash_weight: 0.1, herfindahl: 0.5, top_five_weight: 0.9,
    warnings: [{ level: "high", text: "AAA is 60.0% of the portfolio" }],
    backtest: {
      portfolio_metrics: metrics, market_metrics: metrics, months: 60, first: "2021-01-31", last: "2025-12-31",
      risk_free: 0.03, excluded: [["BRK.B", "no prices"]],
    },
    backtest_note: "",
    breakdown: {
      sectors: [
        { name: "Information Technology", weight: 0.75, funds: [["SPY", 0.15]],
          industries: [{ name: "ELECTRONIC COMPUTERS", weight: 0.6, holdings: [["AAA", 0.6]] }] },
        { name: "Health Care", weight: 0.15, industries: [], funds: [["SPY", 0.15]] },
        { name: "Cash", weight: 0.1, industries: [], funds: [] },
      ],
      market: [["Information Technology", 0.3], ["Health Care", 0.12], ["Energy", 0.04]],
      stocks: 0.6, funds: 0.3, cash: 0.1,
    },
    effective_positions: 2,
  },
};

function upload(status: number, body: unknown) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetch);
  render(<Portfolio />);
  const file = new File(["Account Number,Symbol\n"], "positions.csv", { type: "text/csv" });
  fireEvent.change(screen.getByLabelText("Positions export"), { target: { files: [file] } });
  fireEvent.submit(screen.getByRole("button", { name: "Analyze" }).closest("form")!);
  return fetch;
}

describe("Portfolio", () => {
  it("posts the export and shows its concentration, holdings and backtest", async () => {
    const fetch = upload(200, PAGE);
    expect(await screen.findByRole("heading", { name: "positions.csv" })).toBeTruthy();
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/portfolio");
    expect(init.method).toBe("POST");
    expect((init.body as FormData).get("positions")).toBeInstanceOf(File);
    expect(screen.getAllByRole("alert")[0].textContent).toContain("AAA is 60.0% of the portfolio");
    expect(screen.getByRole("link", { name: "AAA" }).getAttribute("href")).toBe("/stock/aaa/statements");
    expect(screen.getByRole("link", { name: "SPY" }).getAttribute("href")).toBe("/fund/spy/overview");
    expect(screen.getByTitle("under 36 months").textContent).toBe("n/a");
    expect(screen.getByText("(not included)")).toBeTruthy();
    expect(screen.getAllByText("$10,000.00")).toHaveLength(2); // the value and the total
    fireEvent.click(screen.getByRole("button", { name: "Risk" }));
    expect(screen.getByRole("button", { name: "Risk" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("BRK.B: no prices", { exact: false })).toBeTruthy();
    expect(screen.getByText("Sharpe ratio")).toBeTruthy();
  });

  it("breaks the portfolio down by sector beside the S&P 500, and a sector by industry", async () => {
    upload(200, PAGE);
    fireEvent.click(await screen.findByRole("button", { name: "Breakdown" }));
    const row = (name: string) => Array.from(screen.getByRole("rowheader", { name }).closest("tr")!.cells).map((c) => c.textContent);
    expect(row("Information Technology")).toEqual(["Information Technology", "75.0%", "30.0%", "+45.0%"]);
    expect(row("Cash")).toEqual(["Cash", "10.0%", "", ""]);
    expect(row("Energy")).toEqual(["Energy", "0.0%", "4.0%", "-4.0%"]); // an S&P 500 sector not held
    expect(screen.queryByText("Net short slices", { exact: false })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cash" })).toBeNull(); // nothing inside cash to open
    expect(screen.getAllByRole("button", { name: /^Health Care/ })).toHaveLength(2); // its slice and its row

    fireEvent.click(screen.getByRole("button", { name: "Information Technology 75.0%" })); // the slice
    expect(screen.getByRole("heading", { name: /Information Technology/ }).textContent).toContain("75.0% of the portfolio");
    expect(row("ELECTRONIC COMPUTERS")).toEqual(["ELECTRONIC COMPUTERS", "60.0%", "AAA 60.0%"]);
    expect(row("Through funds")).toEqual(["Through funds", "15.0%", "SPY 15.0%"]);
    fireEvent.click(screen.getByRole("button", { name: "Back to sectors" }));
    expect(screen.getByRole("heading", { name: "By sector" })).toBeTruthy();
  });

  it("draws and names every slice, small ones too, with no two neighbors in one color", async () => {
    const sectors = Array.from({ length: 8 }, (_, i) => ({ name: `Sector ${i + 1}`, weight: (9 - i) / 44, industries: [], funds: [["SPY", 0.1]] as [string, number][] }));
    upload(200, { ...PAGE, report: { ...PAGE.report, breakdown: { ...PAGE.report.breakdown!, sectors, market: [] } } });
    fireEvent.click(await screen.findByRole("button", { name: "Breakdown" }));
    const pie = screen.getByRole("group", { name: "Portfolio by sector" });
    const fills = Array.from(pie.querySelectorAll(".slice")).map((slice) => slice.getAttribute("fill"));
    expect(fills).toHaveLength(8);
    fills.forEach((fill, i) => expect(fill).not.toBe(fills[(i + 1) % fills.length]));
    expect(within(pie).getByRole("button", { name: "Sector 8 4.5%" }).textContent).toContain("Sector 8 4.5%"); // its label
    expect(screen.getAllByRole("rowheader")).toHaveLength(8);
    expect(screen.getByText("Yahoo has no S&P 500 sector weights to compare.", { exact: false })).toBeTruthy();
  });

  it("keeps net short slices out of the pie and says so", async () => {
    const sectors = [
      { name: "Energy", weight: 0.9, industries: [], funds: [["XLE", 0.9]] as [string, number][] },
      { name: "Utilities", weight: -0.1, industries: [], funds: [["XLU", -0.1]] as [string, number][] },
    ];
    upload(200, { ...PAGE, report: { ...PAGE.report, breakdown: { ...PAGE.report.breakdown!, sectors, market: [] } } });
    fireEvent.click(await screen.findByRole("button", { name: "Breakdown" }));
    expect(screen.getByRole("group", { name: "Portfolio by sector" }).querySelectorAll(".slice")).toHaveLength(1);
    expect(screen.getByText("Net short slices are in the table only", { exact: false })).toBeTruthy();
  });

  it("says why an export was refused", async () => {
    upload(422, { error: "This is not a positions export." });
    expect((await screen.findByRole("alert")).textContent).toBe("This is not a positions export.");
  });
});

describe("Calculator", () => {
  it("grows and discounts as you type", () => {
    render(<Calculator />);
    expect(screen.getByText("Grown: 153.86. Discounted to today: 64.99.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Years"), { target: { value: "" } });
    expect(screen.getByText("Enter numbers.")).toBeTruthy();
  });
});
