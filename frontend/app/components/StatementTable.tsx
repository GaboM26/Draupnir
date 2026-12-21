import { statementUnit, statementValue } from "@/lib/format";
import type { StatementPeriod, StatementRow } from "@/lib/types";

interface Line {
  first: StatementRow;
  values: Map<string, number | null>; // by period key
}

type FiscalPeriod = Pick<StatementPeriod, "fy" | "fq">;

const periodKey = (period: FiscalPeriod) => `${period.fy} ${period.fq}`;
const periodLabel = (period: FiscalPeriod) => (period.fq === "FY" ? `FY${period.fy}` : `${period.fq} ${period.fy}`);

/** One line per item, its values by period. */
export function pivot(rows: StatementRow[]): Line[] {
  const lines = new Map<string, Line>();
  for (const row of rows) {
    const lineKey = [row.tag_renamed, row.tag_sec, row.uom].join("|"); // two SEC tags can share a name
    const line = lines.get(lineKey) ?? { first: row, values: new Map() };
    line.values.set(periodKey(row), row.value);
    lines.set(lineKey, line);
  }
  return [...lines.values()];
}

/** One financial statement over `periods`, one column each; amounts in millions of USD unless the line says otherwise. */
export default function StatementTable({ title, rows, periods }: { title: string; rows: StatementRow[]; periods: StatementPeriod[] }) {
  return (
    <section>
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p>Not reported for these periods.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">USD millions</th>
                {periods.map((period) => (
                  <th key={periodKey(period)} scope="col" className="num">
                    {periodLabel(period)}
                    <br />
                    <small>{period.end ?? "not filed"}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {pivot(rows).map(({ first, values }, i) => (
                <tr key={i} className={first.line_item === "yes" ? "total" : undefined}>
                  <th scope="row" title={first.label_sec ?? undefined}>
                    {first.tag_renamed} {statementUnit(first.uom) && <small>{statementUnit(first.uom)}</small>}
                  </th>
                  {periods.map((period) => (
                    <td key={periodKey(period)} className="num">
                      {period.end && (statementValue(values.get(periodKey(period)) ?? null, first.uom) || "—")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
