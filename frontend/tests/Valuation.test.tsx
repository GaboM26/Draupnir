import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StockShell from "@/app/components/stock/StockShell";
import Valuation from "@/app/components/stock/Valuation";
import { answers, company } from "./answers";
import { navigation } from "./navigation";

const model = {
  name: "buffett", label: "Buffettology", params: { years: 15, discount: 0.12, exit_pe: null, max_pe: null, growth: null, growth_years: 5, final_growth: 0.04, payout: null },
  blank: { exit_pe: "past P/E range", max_pe: "industry's", growth: "ROE x share kept", payout: "last fiscal year's" },
};
const scenario = (label: string, exit_price: number, value: number, period_return: number) =>
  ({ label, exit_price, value, period_return });
const page = {
  model, company: {},
  result: {
    fiscal_period: "2025Q4", price_date: "2025-12-31", current_price: 38, intrinsic_value: 31, verdict: "Overvalued by 22.58%.",
    steps: [{ label: "Return on equity", shown_value: 20, in_millions: false, formula: "", unit: "%", key: "return_on_equity" }],
    warnings: [{ title: "Growth held to 20%", text: "Return on equity x share kept gives 30.00% a year; held to 20%." }],
    projection: { what: "EPS", start_from: "$2.20 in year 1", growth_years: 14, discount: 0.12, paid_out: 0.5, after: "a sale at 14.5 times earnings" },
    dividends: [1.1, 1.21],
    scenarios: [scenario("Low past P/E (10.0)", 24.2, 22, -0.1), scenario("Median past P/E (14.5)", 35.09, 31, -0.008),
                scenario("High past P/E (19.0)", 45.98, 40, 0.0631)],
  },
  quote: { price: 31, date: "2026-12-21", verdict: "Priced at its estimated intrinsic value.", returns: [0.0154, 0.1, 0.17],
           assumes: "For $31.00 to be fair, EPS has to grow 9.12% a year.", growth: { needed: 0.0912, own: 0.0912, past: null } },
};

function show(query: string, valued: unknown = page) {
  Object.assign(navigation, { path: "/stock/ko/valuation", query });
  answers({ company: company("ko", "Consumer Staples"), "valuation/buffett": { model }, "valuation/buffett?ticker": valued });
  render(<StockShell ticker="ko"><Valuation /></StockShell>);
}

describe("Valuation", () => {
  it("values with Buffettology by default, at each exit P/E", async () => {
    show("period=2025Q4");
    expect(await screen.findByRole("cell", { name: "10.00%" })).toBeTruthy();   // median P/E, today's price
    expect(screen.getByRole("rowheader", { name: "High past P/E (19.0)" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Buffettology" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("img", { name: "Value $31.00 against a price of $31.00" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Valuation" }).getAttribute("aria-current")).toBe("page");
  });

  it("says what growth today's price assumes", async () => {
    show("period=2025Q4");
    const box = (await screen.findByRole("heading", { name: "What today's price assumes" })).parentElement!;
    expect(box.textContent).toContain("Yearly EPS growth needed to earn 12.00% a year9.12%");
    expect(box.textContent).toContain("Buy at $31.00 and you earn 12.00% a year if EPS grows 9.12% a year for 14 years from $2.20 in year 1, then a sale at 14.5 times earnings.");
    expect(box.textContent).not.toContain("Past EPS growth");
  });

  it("says when dividends are left out, and when EPS may shrink", async () => {
    const result = { ...page.result, dividends: [], projection: { ...page.result.projection, paid_out: 0 } };
    show("", { ...page, result, quote: { ...page.quote, growth: { needed: -0.03, own: 0.02, past: null } } });
    const box = (await screen.findByRole("heading", { name: "What today's price assumes" })).parentElement!;
    expect(box.textContent).toContain("needed to earn 12.00% a year before dividends");
    expect(box.textContent).toContain("if EPS shrinks 3.00% a year for 14 years");
  });

  it("does not speak of dividends left out when the company just pays none", async () => {
    const result = { ...page.result, dividends: [0, 0], projection: { ...page.result.projection, paid_out: 0 } };
    show("", { ...page, result });
    const box = (await screen.findByRole("heading", { name: "What today's price assumes" })).parentElement!;
    expect(box.textContent).not.toContain("before dividends");
  });

  it("says it in words when no growth gives today's price", async () => {
    const quote = { ...page.quote, assumes: "Even with EPS doubling every year…", growth: { needed: null, own: 0.09, past: null } };
    show("", { ...page, quote });
    expect(await screen.findByText("Even with EPS doubling every year…")).toBeTruthy();
  });

  it("lists each caution by its title, with the whole of it one click away", async () => {
    show("");
    const title = await screen.findByText("Growth held to 20%");
    const details = title.closest("details")!;
    expect(details.open).toBe(false);
    expect(details.textContent).toContain("gives 30.00% a year; held to 20%");
  });

  it("still shows the value when there is no price today", async () => {
    show("", { ...page, quote: { error: "Yahoo is down" } });
    expect(await screen.findByText("No price today: Yahoo is down")).toBeTruthy();
    expect(screen.getAllByText("$31.00").length).toBe(2);                         // the value, and the median scenario's
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("keeps the settings behind the gear until they are typed", async () => {
    show("period=2025Q4");
    const gear = await screen.findByRole("button", { name: /Settings/ });
    expect(gear.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("textbox", { name: "Exit P/E" })).toBeNull();          // hidden
    fireEvent.click(gear);
    expect((screen.getByRole("textbox", { name: "Exit P/E" }) as HTMLInputElement).placeholder).toBe("past P/E range");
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

  it("explains every setting with the value used, typed, default or worked out", async () => {
    const steps = [{ label: "Growth rate", shown_value: 10, in_millions: false, formula: "", unit: "%", key: "growth", fallback: false }];
    show("growth_years=15&payout=5%25", { ...page, result: { ...page.result, steps } });
    await screen.findByText("Growth: 10.00%");
    const items = [...screen.getByText("What the assumptions mean").closest("details")!.querySelectorAll("li")].map((li) => li.textContent!);
    expect(items.length).toBe(Object.keys(model.params).length);
    expect(items.find((text) => text.startsWith("Growth years: 15 (yours, default 5)"))).toContain("growth slows toward Final growth");
    expect(items.some((text) => text.startsWith("Growth: 10.00% (company specific)"))).toBe(true);
    expect(items.some((text) => text.startsWith("PayoutThe share"))).toBe(true);           // "5%" is no number: no value
    expect(items.some((text) => text.startsWith("Expected return: 12.00% (default)The"))).toBe(true);
    expect(items.some((text) => text.startsWith("Exit P/E: Low past P/E (10.0); Median"))).toBe(true);
  });

  it("shows the values used beside the value, saying which are defaults and which are typed", async () => {
    const step = (key: string, label: string, shown_value: number, unit = "", formula = "") =>
      ({ key, label, shown_value, unit, formula, in_millions: false });
    const steps = [step("return_on_equity", "Return on equity", 20, "%"), step("", "EPS, year 2", 2.42), step("growth", "Growth rate", 10, "%"),
                   step("discount", "Discount rate", 12, "%"), step("sale_pe", "P/E at the sale", 35, "", "median past P/E, limited from 131.72"),
                   step("years", "Years until the sale", 10)];
    show("discount=0.12", { ...page, result: { ...page.result, steps } });
    const list = (await screen.findByRole("heading", { name: "Values used" })).parentElement!.querySelector("dl")!;
    expect([...list.children].map((row) => row.textContent)).toEqual([
      "Return on equity20.00%", "Growth rate10.00%",
      "P/E at the sale35median past P/E, limited from 131.72"]);
  });

  it("describes each setting on hover: what it is, the value used and where it came from", async () => {
    const step = (key: string, shown_value: number, unit: string, fallback = false) =>
      ({ key, label: key, shown_value, unit, formula: "", in_millions: false, fallback });
    const steps = [step("growth", 10, "%"), step("max_pe", 25, "", true)];                 // no final_growth: it never slides
    show("years=10", { ...page, result: { ...page.result, steps } });
    await screen.findByText("Growth: 10.00%");
    const hint = (name: string) => document.getElementById(screen.getByRole("textbox", { name }).getAttribute("aria-describedby")!)!.textContent;
    expect(hint("Years")).toBe("How long you hold the stock before selling it.10 · yours, default 15");
    expect(hint("Growth years")).toContain("Not used in this valuation");                 // so its years change nothing
    expect(hint("Growth")).toBe("How fast EPS grows a year at first.10.00% · company specific");
    expect(hint("Max P/E")).toBe("The highest P/E to sell at.25 · default");               // no limit for its industry
    expect(hint("Final growth")).toContain("Not used in this valuation");
    cleanup();
    show("years=10", { ...page, result: { ...page.result, steps: [step("max_pe", 35, ""), step("final_growth", 4, "%")] } });
    await screen.findByText("Max P/E: 35");
    expect(hint("Max P/E")).toContain("35 · industry specific");
    expect(hint("Growth years")).toContain("5 · default");
    expect(hint("Fiscal period")).toContain("2025Q4 · the latest filed");
  });

  it("asks Buffettology's expected return in percent beside the value, not among the settings", async () => {
    show("period=2025Q4&years=10");
    const field = (await screen.findByRole("spinbutton", { name: "Expected return" })) as HTMLInputElement;
    expect(field.value).toBe("12");
    expect(field.closest("form")!.textContent).toContain("% a year for the next 10 years");
    expect(screen.queryByRole("textbox", { name: "Discount" })).toBeNull();
    fireEvent.change(field, { target: { value: "14.5" } });
    fireEvent.submit(field.closest("form")!);
    expect(navigation.push).toHaveBeenCalledWith("/stock/ko/valuation?period=2025Q4&years=10&model=buffett&discount=0.145");
  });

  it("words a horizon of one year, and one that is no number", async () => {
    show("years=1");
    expect((await screen.findByRole("spinbutton", { name: "Expected return" })).closest("form")!.textContent).toContain("% a year for the next year");
    cleanup();
    show("years=abc");
    expect((await screen.findByRole("spinbutton", { name: "Expected return" })).closest("form")!.textContent).toContain("% a year until the sale");
  });

  it("drops an expected return that was not submitted when the settings are recalculated", async () => {
    show("");
    cleanup();
    const shell = () => <StockShell ticker="ko"><Valuation /></StockShell>;
    const { rerender } = render(shell());
    fireEvent.change(await screen.findByRole("spinbutton", { name: "Expected return" }), { target: { value: "15" } });
    navigation.query = "years=10";
    rerender(shell());
    expect(((await screen.findByRole("spinbutton", { name: "Expected return" })) as HTMLInputElement).value).toBe("12");
  });

  it("keeps a typed expected return when the settings are recalculated, without opening them", async () => {
    show("discount=0.145");
    expect(((await screen.findByRole("spinbutton", { name: "Expected return" })) as HTMLInputElement).value).toBe("14.5");
    expect(screen.getByRole("button", { name: /Settings/ }).getAttribute("aria-expanded")).toBe("false");
    expect((document.querySelector("#valuation-settings input[name=discount]") as HTMLInputElement).value).toBe("0.145");
  });

  it("switches model keeping only the period", async () => {
    show("period=2025Q4&years=10");
    const dcf = await screen.findByRole("link", { name: "Discounted cash flow" });
    expect(dcf.getAttribute("href")).toBe("/stock/ko/valuation?model=dcf&period=2025Q4");
  });
});
