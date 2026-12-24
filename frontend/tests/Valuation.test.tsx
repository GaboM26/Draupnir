import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StockShell from "@/app/components/stock/StockShell";
import Valuation from "@/app/components/stock/Valuation";
import { answers, company } from "./answers";
import { navigation } from "./navigation";

const model = {
  name: "buffett", label: "Buffettology", params: { years: 15, discount: 0.12, exit_pe: null, growth: null, growth_years: 5, final_growth: 0.04, payout: null },
  blank: { exit_pe: "past P/E range", growth: "ROE x share kept", payout: "last fiscal year's" },
};
const scenario = (label: string, exit_price: number, value: number, period_return: number) =>
  ({ label, exit_price, value, period_return });
const page = {
  model, company: {},
  result: {
    fiscal_period: "2025Q4", price_date: "2025-12-31", current_price: 38, intrinsic_value: 31, verdict: "Overvalued by 22.58%.",
    steps: [{ label: "Return on equity", shown_value: 20, in_millions: false, formula: "", unit: "%" }], warnings: [],
    dividends: [1.1, 1.21],
    projection: { what: "Earnings per share", years: 15, growth: 0.0789, discount: 0.12, after: "a sale at 14.5 times earnings",
                  past_eps_growth: null as number | null },
    scenarios: [scenario("Low past P/E (10.0)", 24.2, 22, -0.1), scenario("Median past P/E (14.5)", 35.09, 31, -0.008),
                scenario("High past P/E (19.0)", 45.98, 40, 0.0631)],
  },
  quote: { price: 31, date: "2026-12-21", verdict: "Priced at its estimated intrinsic value.", returns: [0.0154, 0.1, 0.17],
           growth_needed: 0.0912 as number | null },
};

function show(query: string) {
  Object.assign(navigation, { path: "/stock/ko/valuation", query });
  answers({ company: company("ko", "Consumer Staples"), "valuation/buffett": { model }, "valuation/buffett?ticker": page });
  render(<StockShell ticker="ko"><Valuation /></StockShell>);
}

describe("Valuation", () => {
  it("values with Buffettology by default, at each exit P/E", async () => {
    show("period=2025Q4");
    expect(await screen.findByRole("cell", { name: "10.00% a year" })).toBeTruthy();   // median P/E, today's price
    expect(screen.getByRole("rowheader", { name: "High past P/E (19.0)" })).toBeTruthy();
    expect((screen.getByRole("combobox", { name: "Model" }) as HTMLSelectElement).value).toBe("buffett");
    expect(screen.getByRole("link", { name: "Valuation" }).getAttribute("aria-current")).toBe("page");
  });

  it("says what growth today's price assumes, beside the model's", async () => {
    show("period=2025Q4");
    const box = (await screen.findByRole("heading", { name: "What today's price assumes" })).parentElement!;
    expect(box.textContent).toContain("Earnings per share has to grow 9.12% a year for 15 years, then a sale at 14.5 times earnings");
    expect(box.textContent).toContain("This model projects 7.89% a year on average.");
  });

  it("keeps the settings behind the gear until they are typed", async () => {
    show("period=2025Q4");
    const gear = await screen.findByRole("button", { name: /Settings/ });
    expect(gear.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("textbox", { name: "Exit pe" })).toBeNull();          // hidden
    fireEvent.click(gear);
    expect((screen.getByRole("textbox", { name: "Exit pe" }) as HTMLInputElement).placeholder).toBe("past P/E range");
  });

  it("keeps the gear closed when the address holds only the defaults (as after a Recalculate)", async () => {
    show("model=buffett&period=2025Q4&years=15&discount=0.12&exit_pe=&growth=");
    expect((await screen.findByRole("button", { name: /Settings/ })).getAttribute("aria-expanded")).toBe("false");
  });

  it("opens the settings when one is typed in the address", async () => {
    show("years=10");
    expect((await screen.findByRole("button", { name: /Settings/ })).getAttribute("aria-expanded")).toBe("true");
    expect((screen.getByRole("textbox", { name: "Years" }) as HTMLInputElement).value).toBe("10");
  });

  it("switches model keeping only the period", async () => {
    show("period=2025Q4&years=10");
    fireEvent.change(await screen.findByRole("combobox", { name: "Model" }), { target: { value: "dcf" } });
    expect(navigation.push).toHaveBeenCalledWith("/stock/ko/valuation?model=dcf&period=2025Q4");
  });
});
