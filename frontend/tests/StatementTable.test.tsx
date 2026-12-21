import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StatementTable from "@/app/components/StatementTable";
import type { StatementPeriod, StatementRow } from "@/lib/types";

const row = (tag: string, value: number, uom: string, over: Partial<StatementRow> = {}): StatementRow => ({
  tag_sec: tag, label_sec: null, report: null, line: null, stmt: "IS", data_date: "20251231", fy: "2025", fq: "FY",
  qtrs: "4", uom, tag_renamed: tag, value, line_item: null, url: null, ...over,
});
const years: StatementPeriod[] = [
  { fy: "2025", fq: "FY", end: "2025-12-31" }, { fy: "2024", fq: "FY", end: "2024-12-31" }, { fy: "2023", fq: "FY", end: null },
];
const cells = (name: string) =>
  within(screen.getByRole("rowheader", { name }).closest("tr")!).getAllByRole("cell").map((cell) => cell.textContent);

describe("StatementTable", () => {
  it("shows one column per period, newest first, USD in millions and EPS as filed", () => {
    render(
      <StatementTable
        title="Income statement"
        periods={years}
        rows={[
          row("Revenue", 47_941_000_000, "USD", { line_item: "yes" }),
          row("EPS", 3.04, "USD/shares"),
          row("Revenue", 45_754_000_000, "USD", { fy: "2024", line_item: "yes" }),
        ]}
      />,
    );
    expect(screen.getAllByRole("columnheader").map((th) => th.textContent)).toEqual([
      "USD millions", "FY20252025-12-31", "FY20242024-12-31", "FY2023not filed"]);
    expect(cells("Revenue")).toEqual(["47,941.0", "45,754.0", ""]);
    expect(screen.getByRole("rowheader", { name: "Revenue" }).closest("tr")!.className).toBe("total");
    expect(cells("EPS $ per share")).toEqual(["3.04", "—", ""]); // missing from a filed year; blank where nothing was filed
  });

  it("labels quarters", () => {
    render(<StatementTable title="Cash flow" periods={[{ fy: "2025", fq: "Q3", end: "2025-09-30" }]}
                           rows={[row("Cash", 1e6, "USD", { fq: "Q3", qtrs: "0" })]} />);
    expect(screen.getAllByRole("columnheader")[1].textContent).toBe("Q3 20252025-09-30");
  });

  it("keeps two SEC tags of one name apart", () => {
    render(<StatementTable title="Cash flow" periods={years} rows={[row("Cash", 1e6, "USD", { tag_sec: "A" }), row("Cash", 2e6, "USD", { tag_sec: "B" })]} />);
    expect(screen.getAllByRole("rowheader", { name: "Cash" })).toHaveLength(2);
  });

  it("says when the statement is not reported", () => {
    render(<StatementTable title="Cash flow statement" periods={years} rows={[]} />);
    expect(screen.getByText("Not reported for these periods.")).toBeTruthy();
  });
});
