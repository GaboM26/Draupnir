"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { apiUrl } from "@/lib/api";
import { withParam } from "@/lib/params";
import { recentPeriods, recentYears } from "@/lib/periods";
import type { Basis, StatementsPage } from "@/lib/types";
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

const BASES: [Basis, string][] = [
  ["annual", "Yearly"],
  ["quarterly", "Quarterly"],
];

export default function Statements() {
  const { ticker, latest_period, latest_year, company } = useStock();
  const router = useRouter();
  const query = useSearchParams();
  const basis: Basis = query.get("basis") === "quarterly" ? "quarterly" : "annual";
  const param = basis === "annual" ? "year" : "period"; // "period" is the quarter the other pages share
  const latest = basis === "annual" ? latest_year : latest_period;
  const period = query.get(param)?.toUpperCase() || latest;
  const file = { ticker, basis, period };
  const [state, retry] = useApi<StatementsPage>("statements", file);
  const periods = basis === "annual" ? recentYears(latest) : recentPeriods(latest);
  const unit = basis === "annual" ? "years" : "quarters";
  const toBasis = (key: Basis) => {
    const next = new URLSearchParams(query);
    next.delete("year");
    return withParam(next, "basis", key === "annual" ? null : key);
  };
  return (
    <>
      <div className="toolbar">
        <nav className="switch" aria-label="Statements by">
          {BASES.map(([key, name]) => (
            <Link key={key} href={toBasis(key)} scroll={false} aria-current={basis === key ? "true" : undefined}>
              {name}
            </Link>
          ))}
        </nav>
        <label>
          Five {unit} to{" "}
          <select value={period} onChange={(event) => router.push(withParam(query, param, event.target.value))}>
            {(periods.includes(period) ? periods : [period, ...periods]).map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </label>
        <p>
          <a href={apiUrl("statements/csv", file)}>Download CSV</a>{" "}
          <a href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${company.cik_id}`}>
            Filings on EDGAR
          </a>
        </p>
      </div>
      <Answer state={state} retry={retry} loading={`Loading the five ${unit} to ${period}…`}>
        {(page) => (
          <>
            <p className="hint">
              Newest first. {basis === "annual" ? "Full fiscal years" : "Single quarters"}; the CSV keeps exact values.
            </p>
            {STATEMENTS.map(([stmt, title]) => (
              <StatementTable key={stmt} title={title} rows={page.tables[stmt]} periods={page.periods} />
            ))}
            <h2>Analysts&apos; consensus</h2>
            <ConsensusLine consensus={page.consensus} />
          </>
        )}
      </Answer>
    </>
  );
}
