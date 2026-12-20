import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TickerList from "@/app/tickers/TickerList";

function answer(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

afterEach(() => vi.unstubAllGlobals());

describe("TickerList", () => {
  it("filters by name or ticker as you type", async () => {
    answer(200, [{ ticker: "ko", name: "COCA COLA CO" }, { ticker: "pep", name: "PEPSICO INC" }]);
    render(<TickerList />);
    expect(await screen.findByText("2 tickers listed by SEC.", { exact: false })).toBeTruthy();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "cola" } });
    expect(screen.queryByText("PEPSICO INC")).toBeNull();
    expect(screen.getByRole("link", { name: "KO" }).getAttribute("href")).toBe("/stock/ko/statements");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "PEP" } });
    expect(screen.getByText("PEPSICO INC")).toBeTruthy();
    expect(screen.queryByText("COCA COLA CO")).toBeNull();
  });

  it("shows why the list is missing", async () => {
    answer(503, { error: "SEC could not be reached." });
    render(<TickerList />);
    expect((await screen.findByRole("alert")).textContent).toBe("SEC could not be reached.");
    expect(screen.getByRole("heading", { name: "All companies" })).toBeTruthy();
  });
});
