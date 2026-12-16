const FIRST_YEAR = 2009; // SEC's structured data starts here

/** Fiscal quarters from the latest ("2026Q3") back to when SEC's structured data starts. */
export function recentPeriods(latest: string): string[] {
  const periods: string[] = [];
  let year = Number(latest.slice(0, 4));
  let quarter = Number(latest.slice(5));
  while (year >= FIRST_YEAR) {
    periods.push(`${year}Q${quarter}`);
    quarter -= 1;
    if (quarter === 0) [year, quarter] = [year - 1, 4];
  }
  return periods;
}
