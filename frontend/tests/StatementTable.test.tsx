import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StatementTable from "@/app/components/StatementTable";
import type { StatementRow } from "@/lib/types";

const row = (tag: string, value: number, uom: string, over: Partial<StatementRow> = {}): StatementRow => ({
  tag_sec: tag, label_sec: null, report: null, line: null, stmt: "IS", data_date: "20251231", fy: "2025", fq: "Q4",
  qtrs: "0", uom, tag_renamed: tag, value, line_item: null, url: null, ...over,
});
const cells = (name: string) =>
  within(screen.getByRole("rowheader", { name }).closest("tr")!).getAllByRole("cell").map((cell) => cell.textContent);

describe("StatementTable", () => {
  it("sets the quarter beside the full year, USD in millions and EPS as filed", () => {
    render(
      <StatementTable
        title="Income statement"
        rows={[
          row("Revenue", 47_941_000_000, "USD", { fq: "FY", qtrs: "4", line_item: "yes" }),
          row("EPS", 3.04, "USD/shares", { fq: "FY", qtrs: "4" }),
          row("Revenue", 11_822_000_000, "USD", { line_item: "yes" }),
        ]}
      />,
    );
    expect(screen.getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["USD millions", "Q4 2025", "FY2025"]);
    expect(cells("Revenue")).toEqual(["11,822.0", "47,941.0"]);
    expect(screen.getByRole("rowheader", { name: "Revenue" }).closest("tr")!.className).toBe("total");
    expect(cells("EPS $ per share")).toEqual(["—", "3.04"]); // no quarter for it
  });

  it("keeps two SEC tags of one name apart", () => {
    render(<StatementTable title="Cash flow" rows={[row("Cash", 1e6, "USD", { tag_sec: "A" }), row("Cash", 2e6, "USD", { tag_sec: "B" })]} />);
    expect(screen.getAllByRole("rowheader", { name: "Cash" })).toHaveLength(2);
  });

  it("says when the statement is not reported", () => {
    render(<StatementTable title="Cash flow statement" rows={[]} />);
    expect(screen.getByText("Not reported for this period.")).toBeTruthy();
  });
});
