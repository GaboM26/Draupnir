"use client";
import Form from "next/form";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { dollars, number, percent } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { ValuationModel, ValuationPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { Verdict } from "../Badge";
import Facts, { Fact } from "../Facts";
import { useStock } from "./StockShell";

/** The valuation models, the first the default (owner: Buffettology first, the DCF and P/E as overrides). */
export const MODELS = [
  { name: "buffett", label: "Buffettology" },
  { name: "dcf", label: "Discounted cash flow" },
  { name: "pe", label: "Price / earnings" },
];

const label = (key: string) => (key[0].toUpperCase() + key.slice(1)).replaceAll("_", " ");
const returnText = (rate: number | null | undefined) => (rate == null ? "n/a" : `${percent(rate)} a year`);

/** The Valuation page: a model picked from the dropdown (`?model=`), its settings, the value and how it was worked out. */
export default function Valuation() {
  const { ticker } = useStock();
  const router = useRouter();
  const query = useSearchParams();
  const requested = query.get("model");
  const name = MODELS.some((model) => model.name === requested) ? requested! : MODELS[0].name;
  const [state, retry] = useApi<{ model: ValuationModel }>(`valuation/${name}`);

  // another model keeps only the period: one model's settings mean nothing to another
  function pick(next: string) {
    const kept = new URLSearchParams({ model: next });
    const period = query.get("period");
    if (period) kept.set("period", period);
    router.push(`${securityHref("stock", ticker, "valuation")}?${kept}`);
  }

  return (
    <>
      <label className="model-picker">
        Model
        <select value={name} onChange={(event) => pick(event.target.value)}>
          {MODELS.map((model) => (
            <option key={model.name} value={model.name}>
              {model.label}
            </option>
          ))}
        </select>
      </label>
      <Answer state={state} retry={retry} loading="Loading the model…">
        {(page) => <Valued key={page.model.name} model={page.model} />}
      </Answer>
    </>
  );
}

function Valued({ model }: { model: ValuationModel }) {
  const { ticker } = useStock();
  const query = useSearchParams();
  const typed = Object.fromEntries(["period", ...Object.keys(model.params)].map((key) => [key, query.get(key) ?? ""]));
  const [state, retry] = useApi<ValuationPage>(`valuation/${model.name}`, { ticker, ...typed });
  // open when a setting in the address differs from its default (a Recalculate writes them all)
  const [open, setOpen] = useState(() =>
    Object.entries(model.params).some(([key, value]) => typed[key] !== "" && typed[key] !== String(value ?? "")),
  );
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
            {!("error" in quote) && quote.assumes && (
              <section className="message">
                <h2>What today&apos;s price assumes</h2>
                <p>{quote.assumes}</p>
              </section>
            )}
            {result.scenarios.length > 0 && (
              <div className="scroll">
                <table>
                  <caption>At each exit P/E</caption>
                  <thead>
                    <tr>
                      <th scope="col">Sale at</th>
                      <th scope="col" className="num">Sale price</th>
                      <th scope="col" className="num">Value today</th>
                      <th scope="col" className="num">Return at today&apos;s price</th>
                      <th scope="col" className="num">Return at {result.price_date} price</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.scenarios.map((scenario, i) => (
                      <tr key={scenario.label}>
                        <th scope="row">{scenario.label}</th>
                        <td className="num">{dollars(scenario.exit_price)}</td>
                        <td className="num">{dollars(scenario.value)}</td>
                        <td className="num">{"error" in quote ? "n/a" : returnText(quote.returns[i])}</td>
                        <td className="num">{returnText(scenario.period_return)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Answer>
      <h2>Assumptions</h2>
      {/* keyed so the inputs follow the address */}
      <Form key={query.toString()} action={securityHref("stock", ticker, "valuation")} className="params">
        <input type="hidden" name="model" value={model.name} />
        <label>
          Fiscal period
          <input name="period" defaultValue={typed.period} pattern="\d{4}[Qq][1-4]" placeholder="latest" />
        </label>
        <button
          type="button"
          className="settings-toggle"
          aria-expanded={open}
          aria-controls="valuation-settings"
          onClick={() => setOpen(!open)}
        >
          <span aria-hidden="true">⚙</span> Settings
        </button>
        <div id="valuation-settings" className="settings" hidden={!open}>
          {Object.entries(model.params).map(([key, value]) => (
            <label key={key}>
              {label(key)}
              <input
                name={key}
                defaultValue={typed[key] || (value ?? "")}
                inputMode="decimal"
                required={open && value !== null} // a hidden input cannot show why it is invalid
                placeholder={value === null ? (model.blank[key] ?? "from history") : undefined}
              />
            </label>
          ))}
        </div>
        <button type="submit">Recalculate</button>
      </Form>
      <Hints model={model.name} />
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

function MaxPe() {
  return (
    <>
      Max P/E left blank is the limit for the company&apos;s industry (software 35, large banks 14, soft drinks 26), from US
      market figures of January 2026 held to 10-35, or 25 where there is none; type your own to replace it.
    </>
  );
}

function Hints({ model }: { model: string }) {
  if (model === "buffett") {
    return (
      <details className="hint">
        <summary>What the assumptions mean</summary>
        <p>
          Buffettology treats the company&apos;s equity like a bond whose interest is its return on equity: the earnings it
          keeps earn that return again, so they grow by return on equity x the share kept (held to 0-20%). That rate holds
          through Growth years (5), then slides to Final growth (4%) by the last year. You collect the
          dividends and sell at the end of the holding period. The first year&apos;s earnings are what the latest balance
          sheet&apos;s equity earns at the record&apos;s return, not last year&apos;s EPS (used only when a very high return
          on a small past equity would more than double it). Years that started with negative equity are left out.
        </p>
        <p>
          Years is the holding period (15 by default; 10, with Growth years also 10, projects like the classic spreadsheet). Discount is the return you require, 12%
          by default: the value is the most you can pay and still earn it. Rates are fractions (0.12 = 12%).
        </p>
        <p>
          Exit P/E left blank sells at the company&apos;s past low, median and high P/E (each fiscal year&apos;s end price /
          that year&apos;s EPS, up to ten years), none over Max P/E; type your own fair multiple to use it instead, whatever Max P/E says. <MaxPe /> Growth left blank is return
          on equity x share kept; type a rate to override it. Payout left blank is the last fiscal year&apos;s dividends /
          earnings. No taxes are taken off.
        </p>
      </details>
    );
  }
  const dcf = model === "dcf";
  return (
    <details className="hint">
      <summary>What the assumptions mean</summary>
      <p>Rates are fractions (0.09 = 9%). Years is the projection horizon.</p>
      <p>
        Growth left blank is analysts&apos; expected EPS growth (Yahoo Finance consensus, held to 0-20%) when valuing the
        latest period; for a past period, or a company analysts do not cover, it comes from the company&apos;s own history
        (P/E) or is 9% (DCF). It is the only forward-looking input.
      </p>
      {!dcf && (
        <p>
          The sale is at the company&apos;s median P/E of the last five years, but not over Max P/E. <MaxPe /> It is applied to
          average earnings of three years, so for a fast grower it is stricter than it looks.
        </p>
      )}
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
