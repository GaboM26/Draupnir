import { ratio } from "@/lib/format";
import type { IndustryComparison, Ratio, RatioGroup } from "@/lib/types";
import Badge from "./Badge";

function Result({ of: { meets, benchmark, value } }: { of: Ratio }) {
  if (meets === true) return <Badge tone="pass">Meets</Badge>;
  if (meets === false) return <Badge tone="fail">Misses</Badge>;
  return benchmark && value === null ? <Badge tone="neutral">No value</Badge> : null;
}

/** A group of ratios: value, industry median and benchmark; how it is computed and what the literature says open under
 * the name. */
export default function RatioTable({ group, medians }: { group: RatioGroup; medians: IndustryComparison["medians"] }) {
  return (
    <section>
      <h2>{group.name}</h2>
      <div className="scroll">
        <table className="ratios">
          <thead>
            <tr>
              <th scope="col">Ratio</th>
              <th scope="col" className="num">Value</th>
              <th scope="col" className="num">Industry median</th>
              <th scope="col">Benchmark</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {group.ratios.map((r) => {
              const median = medians[r.name];
              return (
                <tr key={r.name}>
                  <th scope="row">
                    <details>
                      <summary>{r.name}</summary>
                      {r.formula && <p className="formula">{r.formula}</p>}
                      {r.literature && <p>{r.literature}</p>}
                    </details>
                  </th>
                  <td className="num">
                    {ratio(r.value, r.kind)}
                    {r.value === null && r.missing && <small className="reason">{r.missing}</small>}
                  </td>
                  <td className="num" title={median && `${median[1]} peers`}>
                    {median ? ratio(median[0], r.kind) : "—"}
                  </td>
                  <td>{r.benchmark || "—"}</td>
                  <td>
                    <Result of={r} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
