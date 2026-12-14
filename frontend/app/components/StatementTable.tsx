import { statementUnit, statementValue } from "@/lib/format";
import type { StatementRow } from "@/lib/types";

/** One financial statement: a line per tag, amounts in millions (per-share figures as filed). */
export default function StatementTable({ title, rows }: { title: string; rows: StatementRow[] }) {
  return (
    <>
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p>Not reported for this period.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Line item</th>
                <th>Filer&apos;s label</th>
                <th className="num">Value</th>
                <th>Unit</th>
                <th>Period</th>
                <th>Quarters</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className={row.line_item === "yes" ? "total" : undefined}>
                  <td>{row.tag_renamed}</td>
                  <td>{row.label_sec ?? ""}</td>
                  <td className="num">{statementValue(row.value, row.uom)}</td>
                  <td>{statementUnit(row.uom)}</td>
                  <td>
                    {row.fy}
                    {row.fq}
                  </td>
                  <td>{row.qtrs}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
