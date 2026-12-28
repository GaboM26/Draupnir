import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import FundShell from "@/app/components/fund/FundShell";
import StockShell from "@/app/components/stock/StockShell";
import { tickerParam } from "@/lib/tools";
import { answers, company } from "./answers";
import { navigation } from "./navigation";

const tools = () => screen.getAllByRole("link").map((link) => link.textContent);

describe("StockShell", () => {
  it("offers the Financials comparison to financial companies only", async () => {
    answers({ "company?ticker=jpm": company("jpm", "Financials"), "company?ticker=ko": company("ko", "Consumer Staples") });
    const { unmount } = render(<StockShell ticker="jpm">page</StockShell>);
    expect(await screen.findByText("page")).toBeTruthy();
    expect(tools()).toContain("Financials comparison");
    unmount();
    render(<StockShell ticker="ko">page</StockShell>);
    await screen.findByText("page");
    expect(tools()).not.toContain("Financials comparison");
  });

  it("marks the page shown and keeps the fiscal period", async () => {
    Object.assign(navigation, { path: "/stock/ko/valuation", query: "model=dcf&period=2025Q4&growth=0.1" });
    answers({ company: company("ko", "Consumer Staples") });
    render(<StockShell ticker="ko">page</StockShell>);
    expect((await screen.findByRole("link", { name: "Valuation" })).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Statements" }).getAttribute("href")).toBe("/stock/ko/statements?period=2025Q4");
  });

  it("lists the utilities in a menu that closes on Escape, a click elsewhere and a choice", async () => {
    Object.assign(navigation, { path: "/stock/ko/statements", query: "period=2025Q4" });
    answers({ company: company("ko", "Consumer Staples") });
    render(<StockShell ticker="ko">page</StockShell>);
    const button = await screen.findByRole("button", { name: "Utils" });
    const entry = () => screen.queryByRole("link", { name: "Correlation" });
    expect(entry()).toBeNull();
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(entry()!.getAttribute("href")).toBe("/stock/ko/correlation?period=2025Q4");
    fireEvent.keyDown(document.body, { key: "Escape" }); // where the key goes when the button has no focus (Safari)
    expect(entry()).toBeNull();
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    fireEvent.pointerDown(screen.getByText("page"));
    expect(entry()).toBeNull();
    fireEvent.click(button);
    fireEvent.click(entry()!);
    expect(entry()).toBeNull();
    fireEvent.click(button);
    fireEvent.blur(button, { relatedTarget: null });
    fireEvent.blur(button, { relatedTarget: entry() });
    expect(entry()).toBeTruthy();
    fireEvent.blur(entry()!, { relatedTarget: screen.getByRole("link", { name: "Statements" }) });
    expect(entry()).toBeNull();
  });

  it("sends a fund to its own pages", async () => {
    answers({ company: [404, { error: "SPY is a fund", fund_ticker: "spy" }] });
    render(<StockShell ticker="spy">page</StockShell>);
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/fund/spy/overview"));
    expect(screen.queryByText("page")).toBeNull();
  });

  it("says why there is no company, with a retry", async () => {
    answers({ company: [404, { error: "ZZZ is not in SEC's ticker list." }] });
    render(<StockShell ticker="zzz">page</StockShell>);
    expect((await screen.findByRole("alert")).textContent).toContain("ZZZ is not in SEC's ticker list.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("FundShell", () => {
  const fund = { kind: "stock", holdings: null, summary: null, bond: null, expected: null, profile: null, profile_note: "none",
                 quote: { error: "no price" }, premium: null, capm: null };

  it("shows only the pages the fund has: a breakdown for stock funds only", async () => {
    answers({ "fund?ticker=gld": { ...fund, kind: "other" }, "fund?ticker=vti": fund });
    const { unmount } = render(<FundShell ticker="gld">page</FundShell>);
    await screen.findByText("page");
    expect(tools()).toEqual(["Overview", "Risk"]);
    unmount();
    render(<FundShell ticker="vti">page</FundShell>);
    await screen.findByText("page");
    expect(tools()).toEqual(["Overview", "Breakdown", "Risk"]);
  });

  it("offers the stock pages when the ticker is not a fund", async () => {
    answers({ fund: [404, { error: "KO is not a fund SEC lists." }] });
    render(<FundShell ticker="ko">page</FundShell>);
    expect((await screen.findByRole("link")).getAttribute("href")).toBe("/stock/ko/statements");
  });
});

it("takes only what can be a ticker from an address", () => {
  expect(tickerParam("BRK.B")).toBe("brk.b");
  expect(tickerParam("%3Cscript%3E")).toBeNull();
  expect(tickerParam("..")).toBeNull();
});
