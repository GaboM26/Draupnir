"use client";
import Form from "next/form";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { amount, dollars, longDate, number, percent } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { Step, ValuationModel, ValuationPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { verdictTone } from "../Badge";
import { useStock } from "./StockShell";
import ValueScale from "./ValueScale";

/** The valuation models, the first the default (owner: Buffettology first, the DCF and P/E as overrides). */
export const MODELS = [
  { name: "buffett", label: "Buffettology" },
  { name: "dcf", label: "Discounted cash flow" },
  { name: "pe", label: "Price / earnings" },
];

const LABELS: Record<string, string> = { exit_pe: "Exit P/E", max_pe: "Max P/E" };
const label = (key: string) => LABELS[key] ?? (key[0].toUpperCase() + key.slice(1)).replaceAll("_", " ");
const returnText = (rate: number | null | undefined) => (rate == null ? "n/a" : percent(rate));

/** A step's value with its unit: "111.29%", "$266,666.0 m", "24,186.0 m". */
function stepValue({ shown_value, unit, in_millions }: Step): string {
  if (unit === "%") return `${number(shown_value)}%`;
  if (in_millions) return unit.startsWith("USD") ? `${amount(shown_value, (v) => `$${number(v, 1)}`)} m` : `${number(shown_value, 1)} m`;
  return number(shown_value);
}

/** The Valuation page: a model (`?model=`), what it says the company is worth, and, on demand, its settings and how
 * the value was worked out. */
export default function Valuation() {
  const { ticker } = useStock();
  const query = useSearchParams();
  const requested = query.get("model");
  const name = MODELS.some((model) => model.name === requested) ? requested! : MODELS[0].name;
  const [state, retry] = useApi<{ model: ValuationModel }>(`valuation/${name}`);

  // another model keeps only the period: one model's settings mean nothing to another
  function href(model: string) {
    const kept = new URLSearchParams({ model });
    const period = query.get("period");
    if (period) kept.set("period", period);
    return `${securityHref("stock", ticker, "valuation")}?${kept}`;
  }

  return (
    <div className="valuation">
      <nav className="switch" aria-label="Valuation model">
        {MODELS.map((model) => (
          <Link key={model.name} href={href(model.name)} aria-current={model.name === name ? "page" : undefined}>
            {model.label}
          </Link>
        ))}
      </nav>
      <Answer state={state} retry={retry} loading="Loading the model…">
        {(page) => <Valued key={page.model.name} model={page.model} />}
      </Answer>
    </div>
  );
}

function Valued({ model }: { model: ValuationModel }) {
  const { ticker } = useStock();
  const query = useSearchParams();
  const typed = Object.fromEntries(["period", ...Object.keys(model.params)].map((key) => [key, query.get(key) ?? ""]));
  const [state, retry] = useApi<ValuationPage>(`valuation/${model.name}`, { ticker, ...typed });
  // open when the address has a setting that differs from its default (a Recalculate writes them all)
  const [open, setOpen] = useState(() =>
    Object.entries(model.params).some(([key, value]) => typed[key] !== "" && typed[key] !== String(value ?? "")),
  );
  return (
    <>
      <button
        type="button"
        className="quiet settings-toggle"
        aria-expanded={open}
        aria-controls="valuation-settings"
        onClick={() => setOpen(!open)}
      >
        <span aria-hidden="true">⚙</span> Settings
      </button>
      <section id="valuation-settings" className="settings" aria-label="Settings" hidden={!open}>
        {/* keyed so the inputs follow the address */}
        <Form key={query.toString()} action={securityHref("stock", ticker, "valuation")} className="params">
          <input type="hidden" name="model" value={model.name} />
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
                placeholder={value === null ? (model.blank[key] ?? "from history") : undefined}
              />
            </label>
          ))}
          <button type="submit">Recalculate</button>
        </Form>
        <Hints model={model.name} />
      </section>
      <Answer state={state} retry={retry} loading="Valuing…">
        {(page) => <Result page={page} label={model.label} />}
      </Answer>
    </>
  );
}

function Result({ page: { result, quote }, label }: { page: ValuationPage; label: string }) {
  const today = "error" in quote ? null : quote;
  const verdict = (text: string) => text.replace(/\.$/, "");
  return (
    <>
      <section className="worth" aria-label="Value per share">
        <div>
          <p className="muted">{label} value per share</p>
          <p className="value">{amount(result.intrinsic_value, dollars)}</p>
          {today ? (
            <p className={`verdict ${verdictTone(today.verdict)}`}>{verdict(today.verdict)}</p>
          ) : (
            <p className="muted">No price today: {"error" in quote && quote.error}</p>
          )}
        </div>
        <div>
          {today && <ValueScale tone={verdictTone(today.verdict)} price={today.price} value={result.intrinsic_value} range={result.scenarios.map((s) => s.value)} />}
          <p className="muted basis">
            {today && result.scenarios.length > 1 && "The shaded part spans the values at the sale P/Es below. "}
            {today && Math.min(result.intrinsic_value, ...result.scenarios.map((s) => s.value)) < 0 && "The thin mark is zero. "}
            On figures to {result.fiscal_period}. At that period&apos;s end, {longDate(result.price_date)}, the price was{" "}
            {dollars(result.current_price)}: {verdict(result.verdict).replace(/^[A-Z]/, (first) => first.toLowerCase())}.
          </p>
        </div>
      </section>

      <div className="reading">
        {today?.assumes && <Assumes quote={{ ...today, assumes: today.assumes }} projection={result.projection} />}
        {result.warnings.length > 0 && (
          <section>
            <h2>Read with care</h2>
            <ul className="cautions">
              {result.warnings.map((caution) => (
                <li key={caution.title}>
                  <details>
                    <summary>{caution.title}</summary>
                    <p>{caution.text}</p>
                  </details>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      {result.scenarios.length > 0 && (
        <section>
          <h2 id="exits">What you would earn</h2>
          <p className="hint">The yearly return of buying now, collecting the dividends and selling at each P/E.</p>
          <div className="scroll">
            <table aria-labelledby="exits">
              <thead>
                <tr>
                  <th scope="col">Sale at</th>
                  <th scope="col" className="num">Sale price</th>
                  <th scope="col" className="num">Value today</th>
                  <th scope="col" className="num">Yearly return at today&apos;s price</th>
                  <th scope="col" className="num">At the {result.price_date} price</th>
                </tr>
              </thead>
              <tbody>
                {result.scenarios.map((scenario, i) => (
                  <tr key={scenario.label}>
                    <th scope="row">{scenario.label}</th>
                    <td className="num">{dollars(scenario.exit_price)}</td>
                    <td className="num">{dollars(scenario.value)}</td>
                    <td className="num strong">{returnText(today?.returns[i])}</td>
                    <td className="num muted">{returnText(scenario.period_return)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <details className="workings">
        <summary>How it was calculated</summary>
        <p className="hint">{result.steps.length} steps. Amounts marked m are in millions; the rest are per share or plain numbers.</p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Step</th>
                <th scope="col" className="num">Value</th>
                <th scope="col">Calculation</th>
              </tr>
            </thead>
            <tbody>
              {result.steps.map((step, i) => (
                <tr key={i}>
                  <th scope="row">{step.label}</th>
                  <td className="num">{stepValue(step)}</td>
                  <td className="formula">{step.formula}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

/** The yearly growth today's price needs, beside the model's own and the past; in words when no rate gives the price. */
function Assumes({ quote, projection }: {
  quote: { price: number; verdict: string; assumes: string; growth: Record<"needed" | "own" | "past", number | null> | null };
  projection: ValuationPage["result"]["projection"];
}) {
  const growth = quote.growth;
  if (!projection || !growth || growth.needed === null) {
    return (
      <section>
        <h2>What today&apos;s price assumes</h2>
        <p>{quote.assumes}</p>
      </section>
    );
  }
  // a DCF discounts at the cost of all capital, so its rate is not what a shareholder earns
  const earns = projection.what === "EPS";
  const rate = `${percent(projection.discount)} a year${projection.paid_out ? "" : " before dividends"}`;
  const pace = `${projection.what} ${growth.needed < 0 ? "shrinks" : "grows"} ${percent(Math.abs(growth.needed))} a year`;
  const signed = (rate: number) => amount(rate, percent);
  return (
    <section>
      <h2>What today&apos;s price assumes</h2>
      <dl className="growth">
        <div className="needed">
          <dt>
            Yearly {projection.what} growth needed {earns ? `to earn ${rate}` : "for a fair price"}
          </dt>
          <dd className={verdictTone(quote.verdict)}>{signed(growth.needed)}</dd>
        </div>
        {growth.own !== null && (
          <div>
            <dt>Growth behind the model&apos;s value</dt>
            <dd>{signed(growth.own)}</dd>
          </div>
        )}
        {growth.past !== null && (
          <div>
            <dt>Past EPS growth</dt>
            <dd>{signed(growth.past)}</dd>
          </div>
        )}
      </dl>
      <p className="hint">
        {earns
          ? `Buy at ${dollars(quote.price)} and you earn ${rate} (the discount rate) if ${pace}`
          : `${dollars(quote.price)} is a fair price at a ${percent(projection.discount)} discount rate if ${pace}`}{" "}
        for {projection.growth_years} year{projection.growth_years > 1 && "s"} from {projection.start_from}, then{" "}
        {projection.after}. {earns ? "Anything better earns you more, anything worse less." : "Anything better makes it cheap, anything worse expensive."}
        {growth.past !== null && " Past growth compares three-year medians of 10-K EPS, seven years apart."}
      </p>
    </section>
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
