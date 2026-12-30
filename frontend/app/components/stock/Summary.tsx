"use client";
import Form from "next/form";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment } from "react";
import { figure } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { SummaryPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { useStock } from "./StockShell";

/** Graham's comparison table (The Intelligent Investor, ch. 18): the company beside a related one, or chosen ones. */
export default function Summary() {
  const { ticker } = useStock();
  const compare = useSearchParams().get("compare")?.trim() ?? "";
  const [state, retry] = useApi<SummaryPage>("financial_summary", { tickers: ticker, compare });
  const here = securityHref("stock", ticker, "summary");
  return (
    <>
      <p className="hint">
        The table Benjamin Graham uses to compare companies in <cite>The Intelligent Investor</cite>, chapter 18: figures from
        the latest 10-K at today&apos;s price, beside the company closest in size in its industry (Yahoo Finance) unless you
        choose others.
      </p>
      <Form key={compare} action={here} className="toolbar">
        <label>
          Compare with <input name="compare" defaultValue={compare} autoComplete="off" placeholder="e.g. pep mnst" />
        </label>
        <button type="submit">Compare</button>
        {compare && <Link href={here}>Back to the related company</Link>}
      </Form>
      <Answer state={state} retry={retry} loading="Comparing…">
        {({ summaries, related_to, rows, errors }) => (
          <>
            {errors.length > 0 && (
              <div className="message" role="alert">
                {errors.map((error) => (
                  <p key={error}>{error}</p>
                ))}
              </div>
            )}
            <div className="scroll">
              <table className="comparison">
                <thead>
                  <tr>
                    <th scope="col">Figure</th>
                    {summaries.map((s) => (
                      <th key={s.ticker} scope="col" className={s.ticker === ticker ? "num own" : "num"}>
                        {s.ticker === ticker ? (
                          s.company_name
                        ) : (
                          <Link href={securityHref("stock", s.ticker, "summary")}>{s.company_name}</Link>
                        )}
                        <small>
                          {s.ticker.toUpperCase()} · FY{s.fiscal_year}
                        </small>
                        {related_to[s.ticker] && <small>{related_to[s.ticker]}</small>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, i) => (
                    <Fragment key={row.key}>
                      {row.section !== (rows[i - 1]?.section ?? "") && (
                        <tr className="section">
                          <th colSpan={summaries.length + 1}>{row.section}</th>
                        </tr>
                      )}
                      <tr>
                        <th scope="row">{row.label}</th>
                        {summaries.map((s) => {
                          const f = s.figures[i];
                          return (
                            <td key={s.ticker} className={s.ticker === ticker ? "num own" : "num"}>
                              {figure(f.value, f.kind)}
                              {f.note && <small className="reason">{f.note}</small>}
                            </td>
                          );
                        })}
                      </tr>
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <ul className="hint">
              {summaries.flatMap((s) => s.notes.map((note) => <li key={`${s.ticker} ${note}`}>{s.ticker.toUpperCase()}: {note}</li>))}
              <li>
                Price/earnings is on the last full fiscal year&apos;s earnings, as in Graham&apos;s table. The Key ratios page uses the
                last four quarters (TTM), so the two differ when earnings have moved since.
              </li>
              <li>Balance-sheet and per-share figures are at the end of the fiscal year shown. Debt is short- plus long-term borrowings.</li>
              <li>
                With warrants outstanding, P/E and price/book use the price adjusted for warrants (Graham, Table 18-7).
                Preferred stock counts in capitalization and is taken out of the common&apos;s book value and earnings, or is
                counted as common when the 10-K reports the shares a conversion would add (Table 18-2).
              </li>
              <li>
                Analysts count EPS before one-off items. Expected growth is their five-year rate when given, else next
                fiscal year&apos;s estimate against the last reported year, annualized.
              </li>
              <li>
                Earnings/book value = net income / equity; working capital/debt = (current assets - current liabilities) /
                debt; interest earned = (pretax income + interest) / interest.
              </li>
            </ul>
          </>
        )}
      </Answer>
    </>
  );
}
