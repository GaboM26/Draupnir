import { statementUnit, statementValue } from "@/lib/format";
import type { StatementRow } from "@/lib/types";

interface Line {
  first: StatementRow;
  values: Map<string, number | null>; // by column
}

const column = (row: StatementRow) => (row.fq === "FY" ? `FY${row.fy}` : `${row.fq} ${row.fy}`);

/** One line per item and one column per period: a fiscal year's last filing has both its quarter and the year. */
export function pivot(rows: StatementRow[]): { columns: string[]; lines: Line[] } {
  const lines = new Map<string, Line>();
  for (const row of rows) {
    const key = [row.tag_renamed, row.tag_sec, row.uom].join("|"); // two SEC tags can share a name
    const line = lines.get(key) ?? { first: row, values: new Map() };
    line.values.set(column(row), row.value);
    lines.set(key, line);
  }
  const columns = [...new Set(rows.map(column))].sort((a, b) => Number(a.startsWith("FY")) - Number(b.startsWith("FY")));
  return { columns, lines: [...lines.values()] };
}

/** One financial statement, amounts in millions of USD unless the line says otherwise. */
export default function StatementTable({ title, rows }: { title: string; rows: StatementRow[] }) {
  const { columns, lines } = pivot(rows);
  return (
    <section>
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p>Not reported for this period.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">USD millions</th>
                {columns.map((name) => (
                  <th key={name} scope="col" className="num">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {lines.map(({ first, values }, i) => (
                <tr key={i} className={first.line_item === "yes" ? "total" : undefined}>
                  <th scope="row" title={first.label_sec ?? undefined}>
                    {first.tag_renamed} {statementUnit(first.uom) && <small>{statementUnit(first.uom)}</small>}
                  </th>
                  {columns.map((name) => (
                    <td key={name} className="num">
                      {statementValue(values.get(name) ?? null, first.uom) || "—"}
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
