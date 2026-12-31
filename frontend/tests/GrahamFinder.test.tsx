import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import GrahamFinder from "@/app/graham-finder/GrahamFinder";
import { answers } from "./answers";

const match = (ticker: string, grade: string, price_passes: boolean | null, discount: number | null) => ({
  ticker, company_name: `${ticker.toUpperCase()} CORP`, sector: "Industrials", grade, fiscal_year: 2025, price: 15,
  price_date: "2026-12-31", value_name: "Graham Number", value: 20, price_passes, discount,
});
const report = {
  finished: "2026-12-31T20:00:00+00:00", listed: 5992, rated: 800, unrated: 55,
  matches: [match("cheap", "Defensive", true, 0.25), match("dear", "Defensive", false, -0.4), match("ent", "Enterprising", false, null)],
};
const status = (changes: object) => ({ running: false, checked: 0, total: null, found: 0, error: "", report: null, ...changes });
const tickers = () => screen.getAllByRole("link").map((link) => link.textContent);
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

afterEach(() => vi.useRealTimers());

describe("GrahamFinder", () => {
  it("lists the companies found, each linked to the tab of its grade, and filters them", async () => {
    answers({ "graham/finder": status({ report }) });
    render(<GrahamFinder />);
    expect(await screen.findByRole("heading", { name: "3 companies found" })).toBeTruthy();
    expect(tickers()).toEqual(["CHEAP", "DEAR", "ENT"]);
    expect(screen.getByRole("link", { name: "DEAR" }).getAttribute("href")).toBe("/stock/dear/graham");
    expect(screen.getByRole("link", { name: "ENT" }).getAttribute("href")).toBe("/stock/ent/graham?investor=enterprising");
    expect(screen.getByText("25% below")).toBeTruthy();
    expect(screen.getByText("40% above")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(tickers()).toEqual(["CHEAP"]);
    fireEvent.click(screen.getByRole("button", { name: "Enterprising (1)" }));
    expect(screen.getByText("None of the companies found.")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(tickers()).toEqual(["ENT"]);
  });

  it("starts a search, follows it and shows its results, then stops asking", async () => {
    vi.useFakeTimers();
    const pages: Record<string, unknown> = { "graham/finder": status({}) };
    const fetch = answers(pages);
    render(<GrahamFinder />);
    await wait(0);
    pages["graham/finder"] = status({ running: true });
    fireEvent.click(screen.getByRole("button", { name: "Start a search" }));
    await wait(0);
    expect(fetch).toHaveBeenLastCalledWith("/api/graham/finder", expect.objectContaining({ method: "POST" }));
    expect(screen.getByRole("status").textContent).toContain("ruling out");
    pages["graham/finder"] = status({ running: true, checked: 1200, total: 1500, found: 40 });
    await wait(5_000);
    expect(screen.getByRole("status").textContent).toBe("Searching: 1,200 of 1,500 companies rated, 40 found.");
    pages["graham/finder"] = status({ report });
    await wait(5_000);
    expect(screen.getByRole("button", { name: "Search again" })).toBeTruthy();
    const asked = fetch.mock.calls.length;
    await wait(60_000);
    expect(fetch).toHaveBeenCalledTimes(asked);
  });

  it("says why a search failed and keeps the last results", async () => {
    answers({ "graham/finder": status({ error: "SEC may be down.", report }) });
    render(<GrahamFinder />);
    expect((await screen.findByRole("alert")).textContent).toBe("SEC may be down.");
    expect(tickers()).toHaveLength(3);
  });

  it("keeps the progress when the server cannot be reached, and asks again by hand", async () => {
    vi.useFakeTimers();
    const pages: Record<string, unknown> = { "graham/finder": status({ running: true, checked: 10, total: 900 }) };
    answers(pages);
    render(<GrahamFinder />);
    await wait(0);
    pages["graham/finder"] = [502, null];
    await wait(5_000);
    expect(screen.getByRole("alert").textContent).toContain("502");
    expect(screen.getByRole("status").textContent).toContain("10 of 900");
    pages["graham/finder"] = status({ report });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await wait(0);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(tickers()).toHaveLength(3);
  });
});
