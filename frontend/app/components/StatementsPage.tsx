"use client";
import Form from "next/form";
import Link from "next/link";
import { type FormEvent, useEffect } from "react";
import { apiUrl } from "@/lib/api";
import { dollars } from "@/lib/format";
import type { StatementsPage as Page } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import ConsensusLine from "./ConsensusLine";
import Industry from "./Industry";
import Message from "./Message";
import StatementTable from "./StatementTable";

const STATEMENTS = [
  ["BS", "Balance sheet"],
  ["IS", "Income statement"],
  ["CF", "Cash flow statement"],
] as const;

/** The form to look up a company's statements; with a ticker, its statements for the period. */
export default function StatementsPage({ ticker, period }: { ticker: string; period: string }) {
  const [state, retry] = useApi<Page>(ticker ? "statements" : null, { ticker, period });

  // Submitting the same query again (after a failure) navigates to the same URL: ask the API again.
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    const form = new FormData(event.currentTarget);
    const typed = (name: string) => String(form.get(name) ?? "").trim();
    if (typed("ticker").toLowerCase() === ticker && typed("period").toUpperCase() === period) retry();
  }

  if (state.status === "done") return <Statements page={state.data} />;
  return (
    <>
      {state.status === "failed" && <Message text={state.error.message} />}
      <h1>Financial statements</h1>
      <p>
        Look up a company&apos;s balance sheet, income statement and cash flow statement for one fiscal quarter, taken
        from SEC filings. Single-quarter values are shown; Q4 also shows the full fiscal year.
      </p>
      {/* keyed so a new search resets the inputs to what the URL says */}
      <Form key={`${ticker} ${period}`} action="/" onSubmit={onSubmit}>
        <label>
          Ticker <input name="ticker" defaultValue={ticker} required autoComplete="off" />
        </label>
        <label>
          Fiscal period <input name="period" defaultValue={period} pattern="\d{4}Q[1-4]" placeholder="latest" />
        </label>
        <button type="submit">Show statements</button>
      </Form>
      {state.status === "loading" && <p className="hint" role="status">Loading {ticker.toUpperCase()} from SEC…</p>}
      <p>
        Not sure of the ticker? See <Link href="/tickers">every listed company</Link>.
      </p>
    </>
  );
}

function Statements({ page }: { page: Page }) {
  const { company, ticker, fiscal_period: period, quote } = page;
  const query = { ticker, period };
  useEffect(() => {
    document.title = `${ticker.toUpperCase()} ${period} · Draupnir`;
  }, [ticker, period]);
  return (
    <>
      <h1>
        {company.name} <small>({ticker.toUpperCase()})</small>
      </h1>
      <Industry company={company} />
      <p>
        Price today:{" "}
        {"error" in quote ? (
          <>not available ({quote.error})</>
        ) : (
          <>
            <strong>{dollars(quote.price)}</strong> (Yahoo Finance, {quote.date})
          </>
        )}
        .
      </p>
      <ConsensusLine consensus={page.consensus} />
      <p>
        Fiscal period {period}, period ending {page.period_end}. CIK {company.cik_id}{company.ein && `, EIN ${company.ein}`}.{" "}
        <a href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${company.cik_id}`}>
          Filings on EDGAR
        </a>
        .
      </p>
      <p>
        <a href={apiUrl("statements/csv", query)}>Download CSV</a> · <a href={apiUrl("statements", query)}>JSON</a>
      </p>
      <p className="hint">
        Amounts are in <strong>millions of USD</strong> (&quot;USD m&quot;) and share counts in millions (&quot;shares
        m&quot;); per-share figures such as EPS are in plain USD. The CSV and JSON downloads keep exact values.
      </p>
      {STATEMENTS.map(([stmt, title]) => (
        <StatementTable key={stmt} title={title} rows={page.tables[stmt]} />
      ))}
    </>
  );
}
