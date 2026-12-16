"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { dollars } from "@/lib/format";
import { withParam } from "@/lib/params";
import type { RatiosPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useIndustry } from "@/lib/useIndustry";
import Answer from "../Answer";
import ConsensusLine from "../ConsensusLine";
import Facts, { Fact } from "../Facts";
import RatioTable from "../RatioTable";
import { useStock } from "./StockShell";
import { WarrantFacts } from "./WarrantFacts";

export default function Ratios() {
  const { ticker } = useStock();
  const query = useSearchParams();
  const standard = query.get("standard") === "graham" ? "graham" : "modern";
  const [state, retry] = useApi<RatiosPage>("ratios", { ticker, standard });
  const [industry, retryIndustry] = useIndustry(ticker);
  return (
    <>
      <div className="toolbar">
        <nav className="switch" aria-label="Benchmarks">
          <Link href={withParam(query, "standard", null)} aria-current={standard === "modern" ? "true" : undefined}>
            Modern benchmarks
          </Link>
          <Link href={withParam(query, "standard", "graham")} aria-current={standard === "graham" ? "true" : undefined}>
            Graham&apos;s benchmarks
          </Link>
        </nav>
        <p className="hint" role="status">
          {industry.status === "failed" ? (
            <>
              No industry medians: {industry.error.message}{" "}
              <button type="button" className="link" onClick={retryIndustry}>
                Try again
              </button>
            </>
          ) : industry.status !== "done" ? (
            "Loading industry medians; the first company of an industry takes a minute or two…"
          ) : (
            industry.data.message || `Industry: ${industry.data.industry}, ${industry.data.peers.length} peers`
          )}
        </p>
      </div>
      <Answer state={state} retry={retry} loading="Working out the ratios…">
        {({ report, consensus }) => (
          <>
            <Facts>
              <Fact label="Latest filing" note={`balance sheet of ${report.period_end}`}>{report.fiscal_period}</Fact>
              <Fact label="Price used" note={report.price_date}>{dollars(report.price)}</Fact>
              <WarrantFacts warrants={report.warrants} />
            </Facts>
            {report.groups.map((group) => (
              <RatioTable key={group.name} group={group} medians={industry.status === "done" ? industry.data.medians : {}} />
            ))}
            <h2>Analysts&apos; consensus</h2>
            <ConsensusLine consensus={consensus} />
            <h2>Notes</h2>
            <ul className="hint">
              {report.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
              <li>Income and cash flow are the four quarters to {report.period_end}.</li>
              <li>
                Benchmarks are market-wide. Margins, P/B and the current ratio differ by industry, so a &quot;Misses&quot;
                there is a prompt to look at the industry median, not a verdict.
              </li>
              {industry.status === "done" && industry.data.peers.length > 0 && (
                <li>
                  Industry medians are over {industry.data.peers.join(", ")}: the largest companies Yahoo Finance lists in
                  the industry, each from its own SEC filings. A median needs at least 3 of them.
                </li>
              )}
            </ul>
          </>
        )}
      </Answer>
    </>
  );
}
