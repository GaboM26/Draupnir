import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import StatementsPage from "@/app/components/StatementsPage";
import type { StatementsPage as Page } from "@/lib/types";

vi.mock("next/form", () => ({ default: (props: object) => <form {...props} /> }));

const PAGE: Page = {
  company: { cik_id: 21344, ticker: "ko", name: "COCA COLA CO", ein: "580628465", sic: 2080,
             sic_description: "BEVERAGES", sector: "Consumer Staples" },
  ticker: "ko", fiscal_period: "2026Q3", period_end: "2026-09-26",
  quote: { price: 70.12, date: "2026-12-12" },
  consensus: { error: "no analyst estimates on this server" },
  tables: { BS: [], IS: [], CF: [] },
};

function answer(status: number, body: unknown) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("StatementsPage", () => {
  it("asks the API for the ticker's statements and shows them", async () => {
    const fetch = answer(200, PAGE);
    render(<StatementsPage ticker="ko" period="" />);
    expect(screen.getByText("Loading KO from SEC…")).toBeTruthy();
    expect(await screen.findByText("COCA COLA CO")).toBeTruthy();
    expect(fetch).toHaveBeenCalledWith("/api/statements?ticker=ko");
    expect(screen.getByText("$70.12")).toBeTruthy();
    expect(screen.getByText("Consumer Staples · Beverages")).toBeTruthy();
    expect(screen.getByText("Download CSV").getAttribute("href")).toBe("/api/statements/csv?ticker=ko&period=2026Q3");
  });

  it("shows the API's message above the form when there is no answer", async () => {
    answer(404, { error: "ZZZ is not in SEC's ticker list." });
    render(<StatementsPage ticker="zzz" period="" />);
    expect((await screen.findByRole("alert")).textContent).toBe("ZZZ is not in SEC's ticker list.");
    expect(screen.getByRole("button", { name: "Show statements" })).toBeTruthy();
  });

  it("shows a fund's message (its page moves here later)", async () => {
    answer(404, { error: "SPY is a fund, not an operating company: see its Fund page.", fund_ticker: "spy" });
    render(<StatementsPage ticker="spy" period="" />);
    expect((await screen.findByRole("alert")).textContent).toContain("SPY is a fund");
  });

  it("asks again when the same search is submitted after a failure", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response("<html>Bad gateway</html>", { status: 502 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(PAGE)));
    vi.stubGlobal("fetch", fetch);
    render(<StatementsPage ticker="ko" period="" />);
    expect((await screen.findByRole("alert")).textContent).toBe("The server answered 502.");
    fireEvent.submit(screen.getByRole("button", { name: "Show statements" }).closest("form")!);
    expect(await screen.findByText("COCA COLA CO")).toBeTruthy();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("asks nothing until a ticker is given", () => {
    const fetch = answer(200, PAGE);
    render(<StatementsPage ticker="" period="" />);
    expect(fetch).not.toHaveBeenCalled();
  });
});
