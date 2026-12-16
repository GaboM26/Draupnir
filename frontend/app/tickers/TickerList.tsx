"use client";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { securityHref } from "@/lib/tools";
import type { TickerRow } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** Every ticker SEC lists, filtered as you type. */
export default function TickerList() {
  const [state] = useApi<TickerRow[]>("tickers");
  const [filter, setFilter] = useState("");
  const needle = useDeferredValue(filter).toLowerCase();

  if (state.status === "failed") {
    return (
      <>
        <p className="message" role="alert">{state.error.message}</p>
        <h1>All companies</h1>
      </>
    );
  }
  const companies = state.status === "done" ? state.data : [];
  const shown = needle
    ? companies.filter((row) => row.name.toLowerCase().includes(needle) || row.ticker.toLowerCase().includes(needle))
    : companies;
  return (
    <>
      <h1>All companies</h1>
      <p>
        {state.status === "done" ? `${companies.length} tickers listed by SEC.` : "Loading SEC's ticker list…"} A
        company&apos;s filings are fetched from SEC when you open it.
      </p>
      <input
        type="search"
        placeholder="Filter by name or ticker"
        aria-label="Filter companies"
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
      />
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Company</th>
              <th>Ticker</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.ticker}>
                <td>{row.name}</td>
                <td>
                  <Link prefetch={false} href={securityHref("stock", row.ticker)}>{row.ticker.toUpperCase()}</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
