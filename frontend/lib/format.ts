// Number formats shared by the pages.

/** "1,234.50" as Python's "{:,.2f}": rounds the exact binary value (1.005 -> "1.00"); only an exact tie (0.125)
 * differs, rounded away from zero here and to even in Python. Null and NaN as "". */
export function number(value: number | null | undefined, digits = 2, grouped = true): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "";
  const fixed = value.toFixed(digits);
  if (!grouped) return fixed;
  const [whole, fraction] = fixed.split(".");
  const withCommas = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return fraction === undefined ? withCommas : `${withCommas}.${fraction}`;
}

/** Units shown in millions on the statements: company-wide amounts and share counts (not per-share figures). */
export function inMillions(uom: string | null): boolean {
  return uom === "USD" || uom === "shares";
}

/** A statement value as shown: millions with one decimal for USD and shares, else plain with two. */
export function statementValue(value: number | null, uom: string | null): string {
  return inMillions(uom) ? number(value === null ? null : value / 1_000_000, 1) : number(value);
}

/** The unit of a statement line when it is not millions of USD, the tables' usual one; "" when it is. */
export function statementUnit(uom: string | null): string {
  if (uom === "USD") return "";
  if (uom === "shares") return "millions";
  return uom === "USD/shares" ? "$ per share" : (uom ?? "");
}

/** An amount that may be missing: "—" when it is; a negative sign before the currency sign ("-$1.20"). */
export function amount(value: number | null, format: (absolute: number) => string): string {
  if (value === null) return "—";
  return `${value < 0 ? "-" : ""}${format(Math.abs(value))}`;
}

export const dollars = (value: number) => `$${number(value)}`;
export const percent = (value: number) => `${number(value * 100, 2, false)}%`;
/** A fraction as a percentage with `digits` decimals ("n/a" when missing). */
export const share = (value: number | null, digits = 1) => (value === null ? "n/a" : `${number(value * 100, digits)}%`);
/** A number with its sign, "+" included; none on what rounds to zero. */
export const signed = (value: number, digits: number) => {
  const rounded = Number(value.toFixed(digits)) || 0; // -0 too
  return `${rounded > 0 ? "+" : ""}${number(rounded, digits)}`;
};
/** An amount in billions of USD ("n/a" when missing). */
export const billions = (value: number | null) => (value === null ? "n/a" : `$${number(value / 1e9, 1)}B`);
export const multiple = (value: number) => number(value, 1);

/** Title Case as Python's str.title(), for SEC's upper-case industry titles ("3D PRINT" -> "3D Print"). */
export function titleCase(text: string): string {
  return text.toLowerCase().replace(/(^|[^a-z])([a-z])/g, (_, before: string, letter: string) => before + letter.toUpperCase());
}

/** A key ratio as shown, by its kind (src/draupnir/models/ratios.py): 12.3x, 12.3%, 1.23%, $12.34, $1,234 m, 1.23. */
export function ratio(value: number | null, kind: string): string {
  if (value === null) return "n/a";
  switch (kind) {
    case "%":
      return `${number(value * 100, 1)}%`;
    case "%2":
      return `${number(value * 100)}%`;
    case "$":
      return amount(value, dollars);
    case "$m": {
      const millions = Math.round(Math.abs(value) / 1_000_000);
      return `${value < 0 && millions ? "-" : ""}$${number(millions, 0)} m`;
    }
    case "#":
      return number(value);
    default:
      return `${number(value, 1)}x`;
  }
}

/** A figure of the financial summary as shown, by its kind (src/draupnir/models/financial_summary.py). */
export function figure(value: number | null, kind: string): string {
  if (value === null) return "—";
  switch (kind) {
    case "price":
      return amount(value, dollars);
    case "usd":
      return amount(value, (v) => `$${number(v, 0)}`);
    case "count":
      return number(value, 0);
    case "multiple":
      return `${number(value, Math.abs(value) < 10 ? 2 : 1)}x`;
    case "percent":
      return `${number(value * 100, 1)}%`;
    case "growth":
      return value < 0 ? `decrease (${number(value * 100, 0)}%)` : `+${number(value * 100, 0)}%`;
    default:
      return String(value); // a year
  }
}

/** "2026-12-15" -> "December 15, 2026", the day as written in every time zone. */
export function longDate(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { dateStyle: "long", timeZone: "UTC" });
}

/** "2026-12-15" -> "December 2026". */
export function monthName(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}
