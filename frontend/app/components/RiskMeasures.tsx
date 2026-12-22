import type { ReactNode } from "react";
import { amount, dollars, number, share } from "@/lib/format";
import type { Backtest } from "@/lib/types";

type Measure = [name: string, value: ReactNode, market: string, says: string];

const usd = (value: number | null) => amount(value, dollars);
const num = (value: number | null) => (value === null ? "n/a" : number(value, 2));

/** The risk measures of a portfolio or fund beside the S&P 500's; `value` is the amount its value at risk is worked out on. */
export function RiskMeasures({ backtest: b, whole, value }: { backtest: Backtest; whole: "portfolio" | "fund"; value: number }) {
  const p = b.portfolio_metrics;
  const m = b.market_metrics;
  const rows: Measure[] = [
    ["Volatility", share(p.volatility), share(m.volatility), "Annualized standard deviation of monthly returns."],
    ["Sharpe ratio", num(p.sharpe), num(m.sharpe),
      "Return over T-bills per unit of total risk. Above 1 is good, above 2 very good; the stock market's long-run figure is about 0.4."],
    ["Sortino ratio", num(p.sortino), num(m.sortino), "Like Sharpe, but only months below T-bills count as risk."],
    ["Beta", <>{num(p.beta.raw)} <small>(adj. {num(p.beta.adjusted)})</small></>, "1.00",
      `How much the ${whole} moves with the market: 1.2 = 12% for the market's 10%. Adjusted = 2/3 raw + 1/3 (betas drift toward 1).`],
    ["Jensen's alpha", share(p.alpha), share(m.alpha),
      "Return a year beyond what its beta earned from the market (CAPM). Positive = added value."],
    ["Treynor ratio", share(p.treynor), share(m.treynor),
      "Return over T-bills per unit of market risk (beta): Sharpe for a portfolio that is one part of a larger one."],
    ["Correlation (R²)", <>{num(p.correlation)} <small>({share(p.r_squared, 0)})</small></>, "1.00",
      `R² is the share of the ${whole}'s swings the market explains; the rest is its own${whole === "portfolio" ? " (company-specific)" : ""} risk.`],
    ["Tracking error", share(p.tracking_error), "n/a", `How far the ${whole} strays from the market a year (standard deviation of the difference).`],
    ["Information ratio", num(p.information_ratio), "n/a", "Return over the market per unit of tracking error. Above 0.5 is good for an active manager."],
    ["Maximum drawdown", share(p.max_drawdown), share(m.max_drawdown), "Largest fall from a month-end peak in the window."],
    ["Value at risk (95%, monthly)", share(p.var_95), share(m.var_95),
      `In one month out of twenty, the loss was at least this (historical, from the window's months); on ${usd(value)}, ${usd(p.var_95 === null ? null : p.var_95 * value)}.`],
  ];
  return <MeasureTable whole={whole} rows={rows} />;
}

/** What it returned a year over the window, beside the S&P 500. */
export function AnnualReturn({ backtest: b, whole }: { backtest: Backtest; whole: "portfolio" | "fund" }) {
  return (
    <MeasureTable
      whole={whole}
      rows={[["Annual return", share(b.portfolio_metrics.annual_return), share(b.market_metrics.annual_return), "Compound growth a year over the window."]]}
    />
  );
}

function MeasureTable({ whole, rows }: { whole: "portfolio" | "fund"; rows: Measure[] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Measure</th>
            <th className="num">{whole === "fund" ? "Fund" : "Portfolio"}</th>
            <th className="num">S&amp;P 500 (SPY)</th>
            <th>What it says</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, value, market, says]) => (
            <tr key={name}>
              <td>{name}</td>
              <td className="num">{value}</td>
              <td className="num">{market}</td>
              <td>{says}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
