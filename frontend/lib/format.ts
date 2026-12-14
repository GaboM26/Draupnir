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
export const percent = (value: number) => `${number(value * 100, 2, false)}%`;
export const multiple = (value: number) => number(value, 1);

/** Title Case as Python's str.title(), for SEC's upper-case industry titles ("3D PRINT" -> "3D Print"). */
export function titleCase(text: string): string {
  return text.toLowerCase().replace(/(^|[^a-z])([a-z])/g, (_, before: string, letter: string) => before + letter.toUpperCase());
}
