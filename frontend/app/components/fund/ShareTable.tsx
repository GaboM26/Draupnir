import { share } from "@/lib/format";
import type { Share } from "@/lib/types";

/** Parts of a whole, each with a bar of its size. */
export default function ShareTable({ title, of, rows, digits = 1 }: { title: string; of: string; rows: Share[]; digits?: number }) {
  if (rows.length === 0) return null;
  return (
    <section>
      <h3>{title}</h3>
      <table className="shares">
        <thead>
          <tr>
            <th scope="col">{title}</th>
            <th scope="col" className="num">
              {of}
            </th>
            <td />
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, fraction]) => (
            <tr key={name}>
              <th scope="row">{name}</th>
              <td className="num">{share(fraction, digits)}</td>
              <td className="bar" aria-hidden="true">
                <div style={{ width: `${Math.min(Math.max(fraction, 0), 1) * 100}%` }} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
