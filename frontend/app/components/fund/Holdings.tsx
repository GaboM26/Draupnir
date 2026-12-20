"use client";
import Link from "next/link";
import { number, share } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import { useFund } from "./FundShell";
import ShareTable from "./ShareTable";

const COUNTRIES = 10;

export default function Holdings() {
  const { holdings, summary, bond } = useFund();
  if (!summary) return <p>This fund files no holdings report.</p>;
  return (
    <>
      <h2>Largest holdings</h2>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Holding</th>
              <th scope="col">Type</th>
              {bond && (
                <>
                  <th scope="col" className="num">Coupon</th>
                  <th scope="col">Maturity</th>
                </>
              )}
              <th scope="col" className="num">USD millions</th>
              <th scope="col" className="num">Share of net assets</th>
            </tr>
          </thead>
          <tbody>
            {summary.largest.map((h, i) => (
              <tr key={i}>
                <th scope="row">
                  {h.name}{" "}
                  {h.ticker && h.is_common_stock && (
                    <Link prefetch={false} href={securityHref("stock", h.ticker)}>{h.ticker}</Link>
                  )}
                  <small className="reason">{h.security}</small>
                </th>
                <td>{h.asset_type}</td>
                {bond && (
                  <>
                    <td className="num">{h.coupon === null ? "" : share(h.coupon, 3)}</td>
                    <td>{h.maturity}</td>
                  </>
                )}
                <td className="num">{number(h.value_usd / 1e6, 1)}</td>
                <td className="num">{share(h.weight, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">
        {summary.largest.length} of {number(summary.count, 0)} positions, as of {holdings?.report_date}.
      </p>
      <div className="columns">
        <ShareTable title="Asset types" of="Share of net assets" rows={summary.shown_asset_mix} digits={2} />
        <ShareTable title="Countries" of="Share of net assets" rows={summary.shown_countries.slice(0, COUNTRIES)} digits={2} />
      </div>
    </>
  );
}
