"use client";
import { useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect } from "react";
import { titleCase } from "@/lib/format";
import { securityHref, STOCK_TOOLS } from "@/lib/tools";
import type { CompanyOverview } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import Price from "../Price";
import ToolNav from "../ToolNav";

const StockContext = createContext<CompanyOverview | null>(null);

/** The company of the page, inside StockShell. */
export function useStock(): CompanyOverview {
  const stock = useContext(StockContext);
  if (!stock) throw new Error("useStock needs a StockShell above it");
  return stock;
}

/** The company's title block and menu around each of its pages, which load once the company has. A fund's ticker is
 * sent to the fund's pages. */
export default function StockShell({ ticker, children }: { ticker: string; children: ReactNode }) {
  const router = useRouter();
  const [state, retry] = useApi<CompanyOverview>("company", { ticker });
  const fund = state.status === "failed" ? state.error.fundTicker : undefined;
  useEffect(() => {
    if (fund) router.replace(securityHref("fund", fund));
  }, [fund, router]);

  if (fund) return <p className="loading" role="status">{ticker.toUpperCase()} is a fund: opening its pages…</p>;
  return (
    <Answer state={state} retry={retry} loading={`Loading ${ticker.toUpperCase()} from SEC…`}>
      {(stock) => (
        <StockContext value={stock}>
          <div className="security">
            <div>
              <h1>
                {stock.company.name} <small>{ticker.toUpperCase()}</small>
              </h1>
              <p className="muted">
                {stock.company.sector ?? "Sector not classified"}
                {stock.company.sic_description && ` · ${titleCase(stock.company.sic_description)}`}
              </p>
            </div>
            <Price quote={stock.quote} />
          </div>
          <ToolNav kind="stock" ticker={ticker} tools={STOCK_TOOLS} subject={stock.company} />
          {children}
        </StockContext>
      )}
    </Answer>
  );
}
