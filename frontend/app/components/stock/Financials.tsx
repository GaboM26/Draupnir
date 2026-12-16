"use client";
import Link from "next/link";
import { Fragment } from "react";
import { comparisonRows, peerMedian, staleTickers } from "@/lib/comparison";
import { ratio } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { FinancialsColumn, PeerSet } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useApis } from "@/lib/useApis";
import Answer from "../Answer";
import { useStock } from "./StockShell";

/** A financial company beside its peers on the measures that matter for one. Which measures and which peers are the
 * API's choice (src/draupnir/services/financials.py); this page shows what it is given. */
export default function Financials() {
  const { ticker } = useStock();
  const [state, retry] = useApi<PeerSet>("financials/peers", { ticker });
  return (
    <Answer state={state} retry={retry} loading="Finding companies to compare with…">
      {(peers) => <Comparison ticker={ticker} peers={peers} />}
    </Answer>
  );
}

function Comparison({ ticker, peers }: { ticker: string; peers: PeerSet }) {
  const tickers = [ticker, ...peers.tickers];
  const uncounted = peers.tickers.filter((t) => peers.outside_median.includes(t));
  const counted = peers.tickers.filter((t) => !uncounted.includes(t));
  const [states, retryFailed] = useApis<FinancialsColumn>("financials", tickers);
  const columns = states.flatMap((state) => (state.status === "done" ? [state.data] : []));
  const loading = tickers.filter((_, i) => states[i].status === "loading");
  const failed = states.flatMap((state, i) =>
    state.status === "failed" ? [{ ticker: tickers[i], message: state.error.message }] : [],
  );
  const byTicker = new Map(columns.map((column) => [column.ticker, column]));
  const rows = comparisonRows(columns);
  const manyGroups = new Set(rows.map((row) => row.group)).size > 1;
  const stale = columns.length ? staleTickers(columns) : [];
  const missing = rows.flatMap((row) =>
    [...row.cells].filter(([, r]) => r.value === null).map(([t, r]) => `${t.toUpperCase()} ${row.name}: ${r.missing}`),
  );
  return (
    <>
      <p>
        Beside: <strong>{peers.name}</strong>. Income figures are each company&apos;s last four reported quarters.
      </p>
      {loading.length > 0 && (
        <p className="loading" role="status">
          Loading {loading.map((t) => t.toUpperCase()).join(", ")} from SEC…
        </p>
      )}
      {failed.length > 0 && (
        <div className="message" role="alert">
          {failed.map((f) => (
            <p key={f.ticker}>
              {f.ticker.toUpperCase()}: {f.message}
            </p>
          ))}
          <button type="button" onClick={retryFailed}>
            Try again
          </button>
        </div>
      )}
      {stale.length > 0 && (
        <p className="message" role="note">
          {stale.map((t) => `${t.toUpperCase()} (to ${byTicker.get(t)!.period_end})`).join(", ")}: older figures than the
          others. SEC&apos;s data feed has nothing newer for {stale.length > 1 ? "them" : "it"} yet, so compare with care.
        </p>
      )}
      {rows.length > 0 && (
        <div className="scroll">
          <table className="comparison">
            <thead>
              <tr>
                <th scope="col">Measure</th>
                {tickers.map((t) => (
                  <th key={t} scope="col" className={t === ticker ? "num own" : "num"} title={byTicker.get(t)?.name}>
                    {t === ticker ? t.toUpperCase() : <Link href={securityHref("stock", t, "financials")}>{t.toUpperCase()}</Link>}
                    <small className={stale.includes(t) ? "stale" : undefined}>{byTicker.get(t)?.fiscal_period ?? (loading.includes(t) ? "…" : "no figures")}</small>
                    {uncounted.includes(t) && <small>not in median</small>}
                  </th>
                ))}
                <th scope="col" className="num">
                  Peer median
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => {
                const any = row.cells.get(ticker) ?? [...row.cells.values()][0];
                const median = peerMedian(row, counted);
                return (
                  <Fragment key={`${row.group}|${row.name}`}>
                    {manyGroups && row.group !== rows[i - 1]?.group && (
                      <tr className="section">
                        <th colSpan={tickers.length + 2}>{row.group}</th>
                      </tr>
                    )}
                    <tr>
                      <th scope="row">
                        <details>
                          <summary>{row.name}</summary>
                          {any.benchmark && <p>Benchmark: {any.benchmark}.</p>}
                          {any.formula && <p className="formula">{any.formula}</p>}
                          {any.literature && <p>{any.literature}</p>}
                        </details>
                      </th>
                      {tickers.map((t) => {
                        const cell = row.cells.get(t);
                        return (
                          <td key={t} className={t === ticker ? "num own" : "num"} title={cell?.missing || cell?.formula}>
                            {cell ? ratio(cell.value, cell.kind) : loading.includes(t) ? "…" : "—"}
                          </td>
                        );
                      })}
                      <td className="num">{median === null ? "—" : ratio(median, any.kind)}</td>
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <ul className="hint">
        {missing.map((text) => (
          <li key={text}>{text}</li>
        ))}
        <li>The median is over the peers with a value, at least 3{uncounted.length > 0 && `, without ${uncounted.map((t) => t.toUpperCase()).join(", ")}`}; dollar amounts follow a company&apos;s size, so they get none.</li>
        {tickers.includes("v") && (
          <li>Visa is a payment network: it lends little, so it has no loan loss provision, its leverage is not a bank&apos;s, and its
            returns are far above one&apos;s.</li>
        )}
      </ul>
    </>
  );
}
