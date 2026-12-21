"use client";
import Link from "next/link";
import { type FormEvent, useState } from "react";
import { ApiError, postForm } from "@/lib/api";
import { amount, dollars, number, share } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { PortfolioPage, Position } from "@/lib/types";
import Facts, { Fact } from "../components/Facts";
import Breakdown from "./Breakdown";

const TABS = [
  ["holdings", "Holdings"],
  ["breakdown", "Breakdown"],
  ["risk", "Risk"],
] as const;
type Tab = (typeof TABS)[number][0];

type State =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; page: PortfolioPage }
  | { status: "failed"; message: string };

const usd = (value: number | null) => amount(value, dollars);
const num = (value: number | null, digits = 2) => (value === null ? "n/a" : number(value, digits));

/** Upload a positions export and see its concentration and risk. The file goes to the API and is kept nowhere. */
export default function Portfolio() {
  const [state, setState] = useState<State>({ status: "idle" });

  async function analyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setState({ status: "loading" });
    try {
      setState({ status: "done", page: await postForm<PortfolioPage>("portfolio", new FormData(event.currentTarget)) });
    } catch (error) {
      setState({ status: "failed", message: error instanceof ApiError ? error.message : "The server could not be reached." });
    }
  }

  return (
    <>
      <h1>Portfolio</h1>
      <p>
        Upload a brokerage positions export (Fidelity&apos;s &quot;Portfolio_Positions&quot; CSV) to see how concentrated it
        is and how it has behaved. The file is read in memory and kept nowhere: upload it again to see it again.
      </p>
      <form className="toolbar" onSubmit={analyze}>
        <label>
          Positions export <input type="file" name="positions" accept=".csv,text/csv" required />
        </label>
        <button type="submit" disabled={state.status === "loading"}>
          Analyze
        </button>
      </form>
      {state.status === "loading" && (
        <p className="loading" role="status">
          Reading the export and pricing five years of returns…
        </p>
      )}
      {state.status === "failed" && (
        <div className="message" role="alert">
          <p>{state.message}</p>
        </div>
      )}
      {state.status === "done" && <Report page={state.page} />}
    </>
  );
}

function Report({ page: { filename, report } }: { page: PortfolioPage }) {
  const [tab, setTab] = useState<Tab>("holdings");
  return (
    <>
      <h2>{filename}</h2>
      <nav className="switch" aria-label="Portfolio views">
        {TABS.map(([key, name]) => (
          <button key={key} type="button" aria-pressed={tab === key} onClick={() => setTab(key)}>
            {name}
          </button>
        ))}
      </nav>
      {tab === "holdings" && <Holdings report={report} />}
      {tab === "breakdown" &&
        (report.breakdown ? <Breakdown breakdown={report.breakdown} /> : <p>No sector breakdown on this server.</p>)}
      {tab === "risk" &&
        (report.backtest === null ? (
          <p>Not available: {report.backtest_note}</p>
        ) : (
          <Backtest backtest={report.backtest} value={report.portfolio.value} />
        ))}
    </>
  );
}

function Holdings({ report }: { report: PortfolioPage["report"] }) {
  const { portfolio, backtest } = report;
  const skipped = portfolio.skipped.length > 0;
  const securities = report.holdings.filter((h) => !h.position.is_cash).length;
  const riskTotal = report.holdings.reduce((sum, h) => sum + (h.risk_share ?? 0), 0);
  return (
    <>
      {report.warnings.length > 0 && (
        <div className="message" role="alert">
          <strong>Concentration:</strong>
          <ul>
            {report.warnings.map((warning) => (
              <li key={warning.text}>{warning.level === "high" ? <strong>{warning.text}</strong> : warning.text}</li>
            ))}
          </ul>
        </div>
      )}
      <Facts>
        <Fact
          label="Value"
          note={[skipped && "without the rows not included", portfolio.as_of && `export of ${portfolio.as_of}, its prices`]
            .filter(Boolean)
            .join("; ")}
        >
          {usd(portfolio.value)}
        </Fact>
        <Fact
          label="Your gain on cost"
          note={`on ${usd(portfolio.cost_basis)}; unrealized, the brokerage's total gain/loss. Not a yearly rate: the export does not say when each lot was bought.`}
        >
          {usd(portfolio.gain)} ({share(portfolio.gain_rate, 2)})
        </Fact>
        <Fact label="Positions" note={`cash ${share(report.cash_weight)}`}>
          {securities} securities
        </Fact>
        <Fact label="Largest five" note="of the portfolio">
          {share(report.top_five_weight)}
        </Fact>
        <Fact
          label="Effective positions"
          note={`1 / Herfindahl index ${num(report.herfindahl, 3)}, cash left out: how many equal positions would be as concentrated; a fund counts as one`}
        >
          {num(report.effective_positions, 1)}
        </Fact>
      </Facts>

      <h3>Holdings</h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Description</th>
              <th className="num">Quantity</th>
              <th className="num">Price</th>
              <th className="num">Value</th>
              <th className="num">Weight</th>
              <th className="num">Cost basis</th>
              <th className="num">Gain</th>
              <th className="num">Beta</th>
              <th className="num">Share of risk</th>
            </tr>
          </thead>
          <tbody>
            {report.holdings.map(({ position, weight, is_fund, beta, risk_share }) => (
              <tr key={position.symbol ?? "cash"}>
                <td>
                  {position.symbol === null ? (
                    "Cash"
                  ) : (
                    <>
                      <Link href={securityHref(is_fund ? "fund" : "stock", position.symbol)}>{position.symbol}</Link>
                      {is_fund && <small> (fund)</small>}
                    </>
                  )}
                </td>
                <PositionCells position={position} />
                <td className="num">{share(weight)}</td>
                <td className="num">{position.cost_basis === null ? "" : usd(position.cost_basis)}</td>
                <Gain position={position} />
                <td className="num">
                  {beta === null ? "" : "error" in beta ? <small title={beta.error}>n/a</small> : num(beta.raw)}
                </td>
                <td className="num">{risk_share === null ? "" : share(risk_share)}</td>
              </tr>
            ))}
            {portfolio.skipped.map((position, i) => (
              <tr key={`skipped ${i}`}>
                <td>
                  {position.symbol} <small>(not included)</small>
                </td>
                <PositionCells position={position} />
                <td />
                <td className="num">{position.cost_basis === null ? "" : usd(position.cost_basis)}</td>
                <Gain position={position} />
                <td />
                <td />
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="total">
              <th colSpan={4}>Total{skipped && <small> (without the rows not included)</small>}</th>
              <th className="num">{usd(portfolio.value)}</th>
              <th className="num">{share(1)}</th>
              <th className="num">{usd(portfolio.cost_basis)}</th>
              <th className="num">
                {usd(portfolio.gain)} <small>({share(portfolio.gain_rate)})</small>
              </th>
              <th className="num">{backtest ? num(backtest.portfolio_metrics.beta.raw) : ""}</th>
              <th className="num">{share(riskTotal)}</th>
            </tr>
          </tfoot>
        </table>
      </div>
      {skipped && (
        <p className="hint">
          Not included: options and other contracts ({usd(portfolio.skipped.reduce((sum, p) => sum + p.value, 0))}). They
          are left out of the value, the weights and every measure on this page.
        </p>
      )}
      <p className="hint">
        Beta: each holding&apos;s own, from up to five years of monthly total returns against SPY. Share of risk: the
        holding&apos;s share of the portfolio&apos;s variance (weight x its covariance with the portfolio / the
        portfolio&apos;s variance); a share well above the weight means the position moves the portfolio more than its size
        suggests.
      </p>
    </>
  );
}

function PositionCells({ position }: { position: Position }) {
  return (
    <>
      <td>{position.description}</td>
      <td className="num">{position.quantity === null ? "" : number(position.quantity, 10).replace(/\.?0+$/, "")}</td>
      <td className="num">{position.price === null ? "" : usd(position.price)}</td>
      <td className="num">{usd(position.value)}</td>
    </>
  );
}

function Gain({ position }: { position: Position }) {
  return (
    <td className="num">
      {position.gain !== null && (
        <>
          {usd(position.gain)} <small>({share(position.gain_rate)})</small>
        </>
      )}
    </td>
  );
}

type BacktestData = NonNullable<PortfolioPage["report"]["backtest"]>;

function Backtest({ backtest: b, value }: { backtest: BacktestData; value: number }) {
  const p = b.portfolio_metrics;
  const m = b.market_metrics;
  const rows: [name: string, portfolio: React.ReactNode, market: string, says: string][] = [
    ["Volatility", share(p.volatility), share(m.volatility), "Annualized standard deviation of monthly returns."],
    ["Sharpe ratio", num(p.sharpe), num(m.sharpe),
      "Return over T-bills per unit of total risk. Above 1 is good, above 2 very good; the stock market's long-run figure is about 0.4."],
    ["Sortino ratio", num(p.sortino), num(m.sortino), "Like Sharpe, but only months below T-bills count as risk."],
    ["Beta", <>{num(p.beta.raw)} <small>(adj. {num(p.beta.adjusted)})</small></>, "1.00",
      "How much the portfolio moves with the market: 1.2 = 12% for the market's 10%. Adjusted = 2/3 raw + 1/3 (betas drift toward 1)."],
    ["Jensen's alpha", share(p.alpha), share(m.alpha),
      "Return a year beyond what its beta earned from the market (CAPM). Positive = added value."],
    ["Treynor ratio", share(p.treynor), share(m.treynor),
      "Return over T-bills per unit of market risk (beta): Sharpe for a portfolio that is one part of a larger one."],
    ["Correlation (R²)", <>{num(p.correlation)} <small>({share(p.r_squared, 0)})</small></>, "1.00",
      "R² is the share of the portfolio's swings the market explains; the rest is its own (company-specific) risk."],
    ["Tracking error", share(p.tracking_error), "n/a", "How far the portfolio strays from the market a year (standard deviation of the difference)."],
    ["Information ratio", num(p.information_ratio), "n/a", "Return over the market per unit of tracking error. Above 0.5 is good for an active manager."],
    ["Maximum drawdown", share(p.max_drawdown), share(m.max_drawdown), "Largest fall from a month-end peak in the window."],
    ["Value at risk (95%, monthly)", share(p.var_95), share(m.var_95),
      `In one month out of twenty, the loss was at least this (historical, from the window's months); on ${usd(value)}, ${usd(p.var_95 === null ? null : p.var_95 * value)}.`],
  ];
  return (
    <>
      <p className="hint">
        Today&apos;s positions held at today&apos;s weights over {b.months} months ({b.first} to {b.last}), monthly total
        returns (dividends reinvested), cash earning the T-bill rate. This describes the portfolio as it stands, not the
        account&apos;s past trades. Risk-free rate: 13-week Treasury bill, {share(b.risk_free, 2)} a year on average over the
        window.
      </p>
      {b.excluded.length > 0 && (
        <div className="message" role="alert">
          <strong>Left out of the backtest</strong> (the other holdings are scaled up to their weight):
          <ul>
            {b.excluded.map(([symbol, why]) => (
              <li key={symbol}>
                {symbol}: {why}
              </li>
            ))}
          </ul>
        </div>
      )}
      <MeasureTable rows={rows} />
      <h3>Backtest returns</h3>
      <p className="hint">
        What today&apos;s holdings, at today&apos;s weights, would have earned over the same {b.months} months ({b.first} to{" "}
        {b.last}), dividends reinvested. Not what your account earned: that depends on when you bought, and is &quot;Your
        gain on cost&quot; above.
      </p>
      <MeasureTable rows={[["Annual return", share(p.annual_return), share(m.annual_return), "Compound growth a year over the window."]]} />
    </>
  );
}

function MeasureTable({ rows }: { rows: [string, React.ReactNode, string, string][] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Measure</th>
            <th className="num">Portfolio</th>
            <th className="num">S&amp;P 500 (SPY)</th>
            <th>What it says</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, portfolio, market, says]) => (
            <tr key={name}>
              <td>{name}</td>
              <td className="num">{portfolio}</td>
              <td className="num">{market}</td>
              <td>{says}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
