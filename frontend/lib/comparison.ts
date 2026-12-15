import type { FinancialsColumn, Ratio } from "./types";

const MIN_FOR_MEDIAN = 3;
const STALE_DAYS = 100; // more than a quarter behind the newest filing compared

export interface Row {
  group: string;
  name: string;
  cells: Map<string, Ratio>; // by ticker
}

/** The measures of every column, in order of first appearance: whatever groups the API sends are compared. */
export function comparisonRows(columns: FinancialsColumn[]): Row[] {
  const rows = new Map<string, Row>();
  for (const column of columns) {
    for (const group of column.groups) {
      for (const ratio of group.ratios) {
        const key = `${group.name}|${ratio.name}`;
        const row = rows.get(key) ?? { group: group.name, name: ratio.name, cells: new Map() };
        row.cells.set(column.ticker, ratio);
        rows.set(key, row);
      }
    }
  }
  return [...rows.values()];
}

/** The median of the peers that have a value; null with too few of them, or for dollar amounts, which follow size. */
export function peerMedian(row: Row, peers: string[]): number | null {
  const found = peers.flatMap((ticker) => row.cells.get(ticker) ?? []).filter((r) => !r.kind.startsWith("$"));
  const values = found.flatMap((r) => r.value ?? []).sort((a, b) => a - b);
  if (values.length < MIN_FOR_MEDIAN) return null;
  const middle = values.length / 2;
  return Number.isInteger(middle) ? (values[middle - 1] + values[middle]) / 2 : values[Math.floor(middle)];
}

/** Tickers whose figures are more than a quarter older than the newest ones compared. */
export function staleTickers(columns: FinancialsColumn[]): string[] {
  const day = (column: FinancialsColumn) => Date.parse(column.period_end) / 86_400_000;
  const newest = Math.max(...columns.map(day));
  return columns.filter((column) => newest - day(column) > STALE_DAYS).map((column) => column.ticker);
}
