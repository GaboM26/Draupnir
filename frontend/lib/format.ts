// Number formats shared by the pages.

/** "1,234.50"; null and NaN as "". */
export function number(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "";
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Units shown in millions on the statements: company-wide amounts and share counts (not per-share figures). */
export function inMillions(uom: string | null): boolean {
  return uom === "USD" || uom === "shares";
}

/** A statement value as shown: millions with one decimal for USD and shares, else plain with two. */
export function statementValue(value: number | null, uom: string | null): string {
  return inMillions(uom) ? number(value === null ? null : value / 1_000_000, 1) : number(value);
}

/** The unit beside a statement value: "USD m", "shares m", else the unit as filed. */
export function statementUnit(uom: string | null): string {
  return inMillions(uom) ? `${uom} m` : (uom ?? "");
}

/** An amount that may be missing: "—" when it is; a negative sign before the currency sign ("-$1.20"). */
export function amount(value: number | null, format: (absolute: number) => string): string {
  if (value === null) return "—";
  return `${value < 0 ? "-" : ""}${format(Math.abs(value))}`;
}

export const dollars = (value: number) => `$${number(value)}`;
export const percent = (value: number) => `${number(value * 100)}%`;
export const multiple = (value: number) => number(value, 1);

/** Title Case for SEC's upper-case industry titles ("ELECTRONIC COMPUTERS" -> "Electronic Computers"). */
export function titleCase(text: string): string {
  return text.toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}
