"use client";
import { share } from "@/lib/format";
import type { Backtest } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { AnnualReturn, RiskMeasures } from "../RiskMeasures";
import { useFund } from "./FundShell";

const EXAMPLE = 10_000; // dollars, for the value at risk

/** The fund's risk and return from its own prices, beside the S&P 500. */
export default function Risk() {
  const { ticker } = useFund();
  const [state, retry] = useApi<Backtest>("fund/risk", { ticker });
  return (
    <Answer state={state} retry={retry} loading="Pricing five years of returns…">
      {(risk) => (
        <>
          <h2>Risk</h2>
          <p className="hint">
            The fund&apos;s monthly total returns (dividends reinvested) over {risk.months} months ({risk.first} to{" "}
            {risk.last}). Risk-free rate: 13-week Treasury bill, {share(risk.risk_free, 2)} a year on average over the window.
          </p>
          <RiskMeasures backtest={risk} whole="fund" value={EXAMPLE} />
          <h3>Returns</h3>
          <AnnualReturn backtest={risk} whole="fund" />
        </>
      )}
    </Answer>
  );
}
