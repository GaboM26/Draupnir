import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Graham from "@/app/components/stock/Graham";
import StockShell from "@/app/components/stock/StockShell";
import { answers, company } from "./answers";
import { navigation } from "./navigation";

const category = (name: string, quality_outcome: string) => ({
  name, quality_outcome, price_outcome: "Fail", quality: [], price: [], intrinsic_value_name: `${name} Number`,
  intrinsic_value: 21.15, intrinsic_value_formula: "", verdict: null,
});
const rating = {
  fiscal_year: 2025, years_loaded: [2009, 2025], price_date: "2026-12-15", current_price: 93.33, grade: "Enterprising",
  defensive: category("Defensive", "Fail"), enterprising: category("Enterprising", "Pass"),
  growth_value: { value: null, formula: "", growth: "", verdict: null }, notes: [], listing: null, warrants: null,
  margin_of_safety: null, target_quoted_price: null,
};

function show(query: string) {
  navigation.query = query;
  answers({ company: company("ko", "Consumer Staples"), graham: { company: {}, listing_note: null, rating } });
  render(<StockShell ticker="ko"><Graham /></StockShell>);
}

describe("Graham", () => {
  it("shows the defensive investor first, with the other's result on its tab", async () => {
    show("margin=past5");
    expect(await screen.findByRole("heading", { name: "Defensive investor" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Enterprising investor" })).toBeNull();
    const other = screen.getByRole("link", { name: "Enterprising Pass" });
    expect(other.getAttribute("href")).toBe("?margin=past5&investor=enterprising");
  });

  it("shows the enterprising investor alone on its tab", async () => {
    show("investor=enterprising");
    expect(await screen.findByRole("heading", { name: "Enterprising investor" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Defensive investor" })).toBeNull();
  });
});
