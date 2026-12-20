"use client";
import Form from "next/form";
import { useSearchParams } from "next/navigation";
import { dollars, number } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { ValuationModel, ValuationPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { Verdict } from "../Badge";
import Facts, { Fact } from "../Facts";
import { useStock } from "./StockShell";

const BLANK: Record<string, string> = { growth: "analysts' consensus", discount: "CAPM" };

const label = (key: string) => (key[0].toUpperCase() + key.slice(1)).replaceAll("_", " ");

/** A valuation model's page: its parameters, the value they give and how it was worked out. */
export function Valuation({ model }: { model: string }) {
  const [state, retry] = useApi<{ model: ValuationModel }>(`valuation/${model}`);
  return (
    <Answer state={state} retry={retry} loading="Loading the model…">
      {(page) => <Valued model={page.model} />}
    </Answer>
  );
}

export const Dcf = () => <Valuation model="dcf" />;
export const PriceEarnings = () => <Valuation model="pe" />;

function Valued({ model }: { model: ValuationModel }) {
  const { ticker } = useStock();
  const query = useSearchParams();
  const typed = Object.fromEntries(["period", ...Object.keys(model.params)].map((key) => [key, query.get(key) ?? ""]));
  const [state, retry] = useApi<ValuationPage>(`valuation/${model.name}`, { ticker, ...typed });
  return (
    <>
      <Answer state={state} retry={retry} loading="Valuing…">
        {({ result, quote }) => (
          <>
            {result.warnings.length > 0 && (
              <div className="message" role="note">
                <strong>Read this value with care</strong>
                <ul>
                  {result.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
            <Facts>
              <Fact label={`${model.label} value per share`} note={`on figures to ${result.fiscal_period}`}>
                {dollars(result.intrinsic_value)}
              </Fact>
              {"error" in quote ? (
                <Fact label="Price today" note={quote.error}>n/a</Fact>
              ) : (
                <Fact label="Price today" note={<Verdict text={quote.verdict} />}>{dollars(quote.price)}</Fact>
              )}
              <Fact label={`Price on ${result.price_date}`} note={<Verdict text={result.verdict} />}>
                {dollars(result.current_price)}
              </Fact>
            </Facts>
          </>
        )}
      </Answer>
      <h2>Assumptions</h2>
      {/* keyed so the inputs follow the address */}
      <Form key={query.toString()} action={securityHref("stock", ticker, model.name)} className="params">
        <label>
          Fiscal period
          <input name="period" defaultValue={typed.period} pattern="\d{4}[Qq][1-4]" placeholder="latest" />
        </label>
        {Object.entries(model.params).map(([key, value]) => (
          <label key={key}>
            {label(key)}
            <input
              name={key}
              defaultValue={typed[key] || (value ?? "")}
              inputMode="decimal"
              required={value !== null}
              placeholder={value === null ? (BLANK[key] ?? "from history") : undefined}
            />
          </label>
        ))}
        <button type="submit">Recalculate</button>
      </Form>
      <Hints dcf={model.name === "dcf"} />
      {state.status === "done" && (
        <>
          <h2>Calculation</h2>
          <p className="hint">
            Company-wide amounts are in millions (USD m, shares m); per-share values, prices and ratios in plain USD.
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col" className="num">Value</th>
                  <th scope="col">Unit</th>
                  <th scope="col">Calculation</th>
                </tr>
              </thead>
              <tbody>
                {state.data.result.steps.map((step, i) => (
                  <tr key={i}>
                    <th scope="row">{step.label}</th>
                    <td className="num">{number(step.shown_value, step.in_millions ? 1 : 2)}</td>
                    <td className="unit">{step.unit}</td>
                    <td className="formula">{step.formula}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

function Hints({ dcf }: { dcf: boolean }) {
  return (
    <details className="hint">
      <summary>What the assumptions mean</summary>
      <p>Rates are fractions (0.09 = 9%). Years is the projection horizon.</p>
      <p>
        Growth left blank is analysts&apos; expected EPS growth (Yahoo Finance consensus, held to 0-20%) when valuing the
        latest period; for a past period, or a company analysts do not cover, it comes from the company&apos;s own history
        (P/E) or is 9% (DCF). It is the only forward-looking input.
      </p>
      <p>
        Discount left blank is the CAPM cost of equity at the period end: the 10-year Treasury yield + beta (five years of
        monthly returns against the S&amp;P 500, adjusted toward 1) x the equity risk premium (5% by default, Kroll&apos;s
        recommendation); 9% when there are not enough prices.
      </p>
      {dcf && (
        <p>
          The DCF blends that cost of equity with the after-tax cost of debt into the WACC; its cash flow adds back after-tax
          interest so it is the whole firm&apos;s, and debt is subtracted once at the end. A typed discount is used as the
          WACC. Fade is how many years after the horizon growth takes to slide down to the terminal rate; 0 drops it there at
          once.
        </p>
      )}
    </details>
  );
}
