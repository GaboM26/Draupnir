"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { apiUrl } from "@/lib/api";
import { recentPeriods } from "@/lib/periods";
import type { StatementsPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import ConsensusLine from "../ConsensusLine";
import StatementTable from "../StatementTable";
import { useStock } from "./StockShell";

const STATEMENTS = [
  ["IS", "Income statement"],
  ["BS", "Balance sheet"],
  ["CF", "Cash flow statement"],
] as const;

export default function Statements() {
  const { ticker, latest_period: latest, company } = useStock();
  const router = useRouter();
  const period = useSearchParams().get("period")?.toUpperCase() || latest;
  const [state, retry] = useApi<StatementsPage>("statements", { ticker, period });
  const periods = recentPeriods(latest);
  const query = { ticker, period };
  return (
    <>
      <div className="toolbar">
        <label>
          Fiscal period{" "}
          <select value={period} onChange={(event) => router.push(`?period=${event.target.value}`)}>
            {(periods.includes(period) ? periods : [period, ...periods]).map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </label>
        <p>
          <a href={apiUrl("statements/csv", query)}>Download CSV</a>{" "}
          <a href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${company.cik_id}`}>
            Filings on EDGAR
          </a>
        </p>
      </div>
      <Answer state={state} retry={retry} loading={`Loading ${period}…`}>
        {(page) => (
          <>
            <p className="hint">Period ending {page.period_end}. The CSV keeps exact values.</p>
            {STATEMENTS.map(([stmt, title]) => (
              <StatementTable key={stmt} title={title} rows={page.tables[stmt]} />
            ))}
            <h2>Analysts&apos; consensus</h2>
            <ConsensusLine consensus={page.consensus} />
          </>
        )}
      </Answer>
    </>
  );
}
