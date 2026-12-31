"use client";
import Link from "next/link";
import { useState } from "react";
import Badge from "@/app/components/Badge";
import { dollars, number } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { FinderReport, FinderStatus, GrahamMatch } from "@/lib/types";
import { useGrahamFinder } from "@/lib/useGrahamFinder";

/** Every listed company that meets Graham's quality criteria, found by a search that runs on the server. */
export default function GrahamFinder() {
  const { status, error, retry, start } = useGrahamFinder();
  return (
    <>
      <h1>Graham finder</h1>
      <p className="hint">
        Searches the companies on US exchanges for those that meet Benjamin Graham&apos;s criteria for the defensive or the
        enterprising investor (<cite>The Intelligent Investor</cite>, chapters 14 and 15), as the Graham rating page grades
        them.
      </p>
      {error && (
        <div className="message" role="alert">
          <p>{error.message}</p>
          <button type="button" onClick={retry}>
            Try again
          </button>
        </div>
      )}
      {status === null ? !error && <p className="loading" role="status">Loading…</p> : <Search status={status} start={start} />}
      {status?.report && <Results report={status.report} />}
    </>
  );
}

function Search({ status: { running, checked, total, found, error, report }, start }: { status: FinderStatus; start: () => void }) {
  if (running) {
    return (
      <div className="finder-progress">
        <p role="status">
          {total === null
            ? "Searching: ruling out companies by the figures SEC publishes for all of them…"
            : "Searching: rating the companies that are left."}
        </p>
        {/* outside the status, which a screen reader reads out at every change */}
        {total !== null && (
          <p>
            {number(checked, 0)} of {number(total, 0)} companies rated, {number(found, 0)} found.
          </p>
        )}
        <progress aria-label="Companies rated" value={total === null ? undefined : checked} max={total ?? undefined} />
        <p className="hint">
          About 40 minutes. You can leave this page; the search stops only when Draupnir does.
          {report && " Until it is done, the last results stay below."}
        </p>
      </div>
    );
  }
  return (
    <>
      {error && <p className="message" role="alert">{error}</p>}
      {!report && <p>No search yet. One takes about 40 minutes, and its results are kept until the next.</p>}
      <button type="button" className={report ? "quiet" : undefined} onClick={start}>
        {report ? "Search again" : "Start a search"}
      </button>
    </>
  );
}

const GRADES = ["Defensive", "Enterprising"];

function Results({ report }: { report: FinderReport }) {
  const [grade, setGrade] = useState<string | null>(null);
  const [cheapOnly, setCheapOnly] = useState(false);
  const count = (name: string) => report.matches.filter((match) => match.grade === name).length;
  const shown = report.matches.filter((match) => (!grade || match.grade === grade) && (!cheapOnly || match.price_passes));
  return (
    <section aria-label="Results">
      <h2>{number(report.matches.length, 0)} companies found</h2>
      <p className="hint">
        On {new Date(report.finished).toLocaleDateString("en-US", { dateStyle: "long" })}, at that day&apos;s
        prices. Of {number(report.listed, 0)} listed companies and funds, {number(report.rated, 0)} were rated in full, and {number(report.without_10k, 0)} could not be, as they file
        no 10-K, mostly foreign companies.{" "}
        {report.failed > 0 && `For ${number(report.failed, 0)} more, SEC or Yahoo Finance gave no usable answer. `}
        The rest were ruled out first, by the figures SEC publishes: a loss in the last five years, too few current assets, or none on the balance sheet (banks, insurers, funds), without which there is no grade.
      </p>
      <div className="finder-filters">
        <nav className="switch" aria-label="Grade">
          <button type="button" aria-pressed={grade === null} onClick={() => setGrade(null)}>
            All
          </button>
          {GRADES.map((name) => (
            <button key={name} type="button" aria-pressed={grade === name} onClick={() => setGrade(name)}>
              {name} ({count(name)})
            </button>
          ))}
        </nav>
        <label>
          <input type="checkbox" checked={cheapOnly} onChange={(event) => setCheapOnly(event.target.checked)} /> Only at a
          price Graham would pay
        </label>
      </div>
      {shown.length === 0 ? <p>None of the companies found.</p> : <Matches matches={shown} />}
      <p className="hint">
        Price passes: at most 15 × earnings and 1.5 × book value for the defensive investor; under 10 × earnings and 1.2 ×
        tangible book value for the enterprising one. Graham&apos;s value is the Graham Number for a defensive company and the
        Serenity Number for an enterprising one. A place to start, not a recommendation: open a company to see each criterion.
      </p>
    </section>
  );
}

function Matches({ matches }: { matches: GrahamMatch[] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th scope="col">Company</th>
            <th scope="col">Sector</th>
            <th scope="col">Grade</th>
            <th scope="col" className="num">Price</th>
            <th scope="col" className="num">Graham&apos;s value</th>
            <th scope="col" className="num">Price against value</th>
            <th scope="col">Graham&apos;s price limits</th>
          </tr>
        </thead>
        <tbody>
          {matches.map((match) => (
            <tr key={match.ticker}>
              <th scope="row">
                <Link prefetch={false} href={ratingHref(match)}>{match.ticker.toUpperCase()}</Link>{" "}
                <small>{match.company_name}</small>
              </th>
              <td>{match.sector ?? "n/a"}</td>
              <td>{match.grade}</td>
              <td className="num">{match.price === null ? "n/a" : dollars(match.price)}</td>
              <td className="num">{match.value === null ? "n/a" : dollars(match.value)}</td>
              <td className="num">
                {match.discount === null
                  ? "n/a"
                  : `${number(Math.abs(match.discount) * 100, 0)}% ${match.discount >= 0 ? "below" : "above"}`}
              </td>
              <td>
                <Badge tone={match.price_passes === null ? "neutral" : match.price_passes ? "pass" : "fail"}>
                  {match.price_passes === null ? "Not known" : match.price_passes ? "Pass" : "Fail"}
                </Badge>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const ratingHref = (match: GrahamMatch) =>
  securityHref("stock", match.ticker, "graham") + (match.grade === "Enterprising" ? "?investor=enterprising" : "");
