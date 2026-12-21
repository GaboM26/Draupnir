"use client";
import Link from "next/link";
import { createContext, type ReactNode, useContext } from "react";
import { FUND_TOOLS, securityHref } from "@/lib/tools";
import type { FundPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import Price from "../Price";
import ToolNav from "../ToolNav";

type Fund = FundPage & { ticker: string };

const FundContext = createContext<Fund | null>(null);

/** The fund of the page, inside FundShell. */
export function useFund(): Fund {
  const fund = useContext(FundContext);
  if (!fund) throw new Error("useFund needs a FundShell above it");
  return fund;
}

/** The fund's title block and menu around each of its pages, which show parts of one API answer; breakdown and risk add their own. */
export default function FundShell({ ticker, children }: { ticker: string; children: ReactNode }) {
  const [state, retry] = useApi<FundPage>("fund", { ticker });
  return (
    <>
      <Answer state={state} retry={retry} loading={`Loading ${ticker.toUpperCase()}'s holdings report from SEC…`}>
        {(fund) => (
          <FundContext value={{ ...fund, ticker }}>
            <div className="security">
              <div>
                <h1>
                  {fund.profile?.name ?? fund.holdings?.fund_name ?? ticker.toUpperCase()}{" "}
                  <small>{ticker.toUpperCase()}</small>
                </h1>
                <p className="muted">
                  {["ETF", fund.profile?.category, fund.profile?.family].filter(Boolean).join(" · ")}
                </p>
              </div>
              <Price quote={fund.quote} />
            </div>
            <ToolNav kind="fund" ticker={ticker} tools={FUND_TOOLS} subject={fund} />
            {children}
          </FundContext>
        )}
      </Answer>
      {state.status === "failed" && state.error.status === 404 && (
        <p>
          Is it a company? <Link href={securityHref("stock", ticker)}>Open {ticker.toUpperCase()} as a stock</Link>.
        </p>
      )}
    </>
  );
}
