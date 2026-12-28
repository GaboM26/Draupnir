"use client";
import Form from "next/form";
import { useParams, usePathname, useSearchParams } from "next/navigation";
import { longDate, monthName, share, signed } from "@/lib/format";
import type { Correlation as CorrelationAnswer } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "./Answer";
import Facts, { Fact } from "./Facts";
import ScatterChart from "./ScatterChart";

const MODERATE = 0.3; // a common rule of thumb, not a standard
const STRONG = 0.7;

/** How closely the stock or fund of the page moves with another one: their monthly returns' correlation. */
export default function Correlation() {
  const ticker = useParams<{ ticker: string }>().ticker.toLowerCase();
  const path = usePathname();
  const query = useSearchParams();
  const other = query.get("with")?.trim() ?? "";
  const period = query.get("period"); // chosen on another page, which the menu goes back to
  const [state, retry] = useApi<CorrelationAnswer>(other ? "correlation" : null, { ticker, with: other });
  return (
    <>
      <h2>Correlation</h2>
      <p className="hint">
        How closely the monthly returns of {ticker.toUpperCase()} and another stock or ETF moved together over the last five
        years, dividends included: 1 is always in step, 0 is no link, -1 is always opposite.
      </p>
      <Form key={other} action={path} className="toolbar">
        <label>
          Compare with{" "}
          <input name="with" defaultValue={other} required maxLength={12} autoComplete="off" autoCapitalize="off" spellCheck={false} placeholder="Ticker, e.g. pep" />
        </label>
        {period && <input type="hidden" name="period" value={period} />}
        <button type="submit">Calculate</button>
      </Form>
      {other && (
        <Answer state={state} retry={retry} loading="Pricing five years of returns…">
          {(found) => <Result found={found} />}
        </Answer>
      )}
    </>
  );
}

function Result({ found }: { found: CorrelationAnswer }) {
  const [first, second] = [found.ticker.toUpperCase(), found.other.toUpperCase()];
  const coefficient = signed(found.coefficient, 2);
  return (
    <>
      <Facts>
        <Fact label={`${first} and ${second}`} note={reading(found.coefficient)}>{coefficient}</Fact>
        <Fact label="Months compared" note={`${longDate(found.first)} to ${longDate(found.last)}`}>{found.months}</Fact>
      </Facts>
      <ScatterChart
        points={found.returns.map((month) => ({ name: monthName(month.month), x: month.ticker, y: month.other }))}
        x={first}
        y={second}
        label={`Monthly returns of ${first} against ${second}, correlation ${coefficient}`}
      />
      <details>
        <summary>Monthly returns</summary>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Month</th>
                <th scope="col" className="num">{first}</th>
                <th scope="col" className="num">{second}</th>
              </tr>
            </thead>
            <tbody>
              {found.returns.toReversed().map((month) => (
                <tr key={month.month}>
                  <th scope="row">{monthName(month.month)}</th>
                  <td className="num">{share(month.ticker)}</td>
                  <td className="num">{share(month.other)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <ul className="hint">
        <li>Correlation is about direction, not size: two securities can be in step while one moves twice as much.</li>
        <li>It describes the past and changes over time; it often rises when the whole market falls. It does not say that one moves the other.</li>
        <li>
          Under {MODERATE} either way is called weak here and {STRONG} or more strong: a common rule of thumb, not a standard.
        </li>
      </ul>
    </>
  );
}

/** The coefficient in words, judged as it is shown (two decimals). */
function reading(coefficient: number): string {
  const size = Math.abs(Number(coefficient.toFixed(2)));
  if (size < MODERATE) return "Weak: little link between their monthly moves";
  const way = coefficient > 0 ? "together" : "in opposite directions";
  return size < STRONG ? `Moderate: they tended to move ${way}` : `Strong: they mostly moved ${way}`;
}
