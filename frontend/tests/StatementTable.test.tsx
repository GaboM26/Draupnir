import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StatementTable from "@/app/components/StatementTable";
import type { StatementRow } from "@/lib/types";

const row = (tag: string, value: number, uom: string, total = false): StatementRow => ({
  tag_sec: tag, label_sec: null, report: null, line: null, stmt: "IS", data_date: "20260930", fy: "2026", fq: "Q3", qtrs: "0", uom,
  tag_renamed: tag, value, line_item: total ? "yes" : null, url: null,
});

describe("StatementTable", () => {
  it("renders USD rows in millions and EPS as filed, totals marked", () => {
    render(
      <StatementTable
        title="Income statement"
        rows={[row("Revenues", 12_455_000_000, "USD", true), row("EPS Diluted", 0.71, "USD/shares")]}
      />,
    );
    const revenue = screen.getByText("Revenues").closest("tr")!;
    expect(within(revenue).getByText("12,455.0")).toBeTruthy();
    expect(within(revenue).getByText("USD m")).toBeTruthy();
    expect(revenue.className).toBe("total");
    const eps = screen.getByText("EPS Diluted").closest("tr")!;
    expect(within(eps).getByText("0.71")).toBeTruthy();
  });

  it("says when the statement is not reported", () => {
    render(<StatementTable title="Cash flow statement" rows={[]} />);
    expect(screen.getByText("Not reported for this period.")).toBeTruthy();
  });
});
