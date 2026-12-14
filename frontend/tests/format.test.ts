import { describe, expect, it } from "vitest";
import { amount, dollars, number, percent, statementUnit, statementValue, titleCase } from "@/lib/format";

describe("statement values", () => {
  it("shows USD and share counts in millions, per-share figures as filed", () => {
    expect(statementValue(1_234_567_890, "USD")).toBe("1,234.6");
    expect(statementUnit("USD")).toBe("USD m");
    expect(statementValue(52_000_000, "shares")).toBe("52.0");
    expect(statementValue(6.4, "USD/shares")).toBe("6.40");
    expect(statementUnit("USD/shares")).toBe("USD/shares");
  });

  it("leaves a missing value blank", () => {
    expect(statementValue(null, "USD")).toBe("");
    expect(statementUnit(null)).toBe("");
  });
});

describe("amounts", () => {
  it("puts the sign before the currency and shows a dash when missing", () => {
    expect(amount(-1.2, dollars)).toBe("-$1.20");
    expect(amount(0.1234, percent)).toBe("12.34%");
    expect(amount(null, dollars)).toBe("—");
  });

  it("title-cases SEC's industry titles as Python does", () => {
    expect(titleCase("ELECTRONIC COMPUTERS")).toBe("Electronic Computers");
    expect(titleCase("3D PRINT")).toBe("3D Print");
  });

  it("rounds and groups as Python's format specs", () => {
    expect(number(1.005)).toBe("1.00");
    expect(number(1234567.891)).toBe("1,234,567.89");
    expect(amount(12.3456, percent)).toBe("1234.56%");
  });
});
