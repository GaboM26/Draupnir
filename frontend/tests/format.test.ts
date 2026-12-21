import { describe, expect, it } from "vitest";
import { amount, dollars, figure, longDate, number, percent, ratio, signed, statementUnit, statementValue, titleCase } from "@/lib/format";

describe("statement values", () => {
  it("shows USD and share counts in millions, per-share figures as filed", () => {
    expect(statementValue(1_234_567_890, "USD")).toBe("1,234.6");
    expect(statementUnit("USD")).toBe("");
    expect(statementValue(52_000_000, "shares")).toBe("52.0");
    expect(statementValue(6.4, "USD/shares")).toBe("6.40");
    expect(statementUnit("USD/shares")).toBe("$ per share");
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

describe("ratio", () => {
  it("shows each kind the API sends", () => {
    expect(ratio(13.67, "x")).toBe("13.7x");
    expect(ratio(0.1772, "%")).toBe("17.7%");
    expect(ratio(0.01296, "%2")).toBe("1.30%");
    expect(ratio(-12.5, "$")).toBe("-$12.50");
    expect(ratio(12_420_000_000, "$m")).toBe("$12,420 m");
    expect(ratio(-70_000_000, "$m")).toBe("-$70 m");
    expect(ratio(-400_000, "$m")).toBe("$0 m");
    expect(ratio(1.234, "#")).toBe("1.23");
    expect(ratio(null, "x")).toBe("n/a");
  });
});

describe("figure", () => {
  it("shows each kind of the financial summary", () => {
    expect(figure(-1.5, "price")).toBe("-$1.50");
    expect(figure(1_234_567, "usd")).toBe("$1,234,567");
    expect(figure(1.234, "multiple")).toBe("1.23x");
    expect(figure(12.34, "multiple")).toBe("12.3x");
    expect(figure(0.59, "growth")).toBe("+59%");
    expect(figure(-0.12, "growth")).toBe("decrease (-12%)");
    expect(figure(1962, "year")).toBe("1962");
    expect(figure(null, "usd")).toBe("—");
  });
});

it("writes a date as its own day in every time zone", () => {
  expect(longDate("2026-12-01")).toBe("December 1, 2026");
});

it("signs a number, but not what rounds to zero", () => {
  expect([1.234, -1.234, -0.01, 0.01].map((value) => signed(value, 1))).toEqual(["+1.2", "-1.2", "0.0", "0.0"]);
});
