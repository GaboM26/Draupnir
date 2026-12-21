import { describe, expect, it } from "vitest";
import { recentPeriods, recentYears } from "@/lib/periods";

describe("periods", () => {
  it("lists quarters back across years to 2009", () => {
    const quarters = recentPeriods("2026Q2");
    expect(quarters.slice(0, 4)).toEqual(["2026Q2", "2026Q1", "2025Q4", "2025Q3"]);
    expect(quarters.at(-1)).toBe("2009Q1");
  });

  it("lists fiscal years back to 2009", () => {
    expect(recentYears("2011")).toEqual(["2011", "2010", "2009"]);
  });
});
