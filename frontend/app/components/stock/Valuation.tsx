"use client";
import Form from "next/form";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { amount, dollars, longDate, number, percent } from "@/lib/format";
import { securityHref } from "@/lib/tools";
import type { Step, ValuationModel, ValuationPage } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import { verdictTone } from "../Badge";
import Facts, { Fact } from "../Facts";
import { useStock } from "./StockShell";
import ValueScale from "./ValueScale";

/** The valuation models, the first the default (owner: Buffettology first, the DCF and P/E as overrides). */
export const MODELS = [
  { name: "buffett", label: "Buffettology" },
  { name: "dcf", label: "Discounted cash flow" },
  { name: "pe", label: "Price / earnings" },
];

/** The model whose discount is the return the investor expects, asked for beside the value and not among the settings. */
const RETURN_MODEL = "buffett";

const LABELS: Record<string, string> = { exit_pe: "Exit P/E", max_pe: "Max P/E" };
const label = (key: string) => LABELS[key] ?? (key[0].toUpperCase() + key.slice(1)).replaceAll("_", " ");
const PLAIN = ["years", "growth_years", "fade", "exit_pe", "max_pe", "sale_pe"]; // counts and multiples; the other settings are rates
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
  const result = state.status === "done" ? state.data.result : null;
  const asksReturn = model.name === RETURN_MODEL;
  const settings = Object.entries(model.params).filter(([key]) => !(asksReturn && key === "discount"));
  // open when the address has a setting that differs from its default (a Recalculate writes them all)
  const [open, setOpen] = useState(() =>
    settings.some(([key, value]) => typed[key] !== "" && typed[key] !== String(value ?? "")),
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
          {asksReturn && typed.discount && <input type="hidden" name="discount" value={typed.discount} />}
          <Field label="Fiscal period" hint={<PeriodHint typed={typed.period} result={result} />}>
            {(describedBy) => (
              <input name="period" defaultValue={typed.period} pattern="\d{4}[Qq][1-4]" placeholder="latest" aria-describedby={describedBy} />
            )}
          </Field>
          {settings.map(([key, value]) => (
            <Field key={key} label={label(key)} hint={<SettingHint setting={key} model={model} typed={typed} result={result} />}>
              {(describedBy) => (
                <input
                  name={key}
                  defaultValue={typed[key] || (value ?? "")}
                  inputMode="decimal"
                  required={value !== null}
                  placeholder={value === null ? (model.blank[key] ?? "from history") : undefined}
                  aria-describedby={describedBy}
                />
              )}
            </Field>
          ))}
          <button type="submit">Recalculate</button>
          <p className="strip">Point at a setting, or click into it, to see what it is and the value used.</p>
        </Form>
        <Assumptions model={model} typed={typed} result={result} />
      </section>
      {asksReturn && (
        <ExpectedReturn
          key={query.toString()}
          rate={typed.discount || String(model.params.discount)}
          years={typed.years || String(model.params.years)}
        />
      )}
      <Answer state={state} retry={retry} loading="Valuing…">
        {(page) => <Result page={page} model={model} typed={typed} />}
      </Answer>
    </>
  );
}

/** A labelled input whose hint shows, in the strip below the fields, while the pointer is over it or the input has the focus. */
function Field({ label, hint, children }: { label: string; hint: ReactNode; children: (describedBy: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="field">
      <label>
        {label}
        {children(id)}
      </label>
      <div id={id} role="tooltip">{hint}</div>
    </div>
  );
}

function PeriodHint({ typed, result }: { typed: string; result: ValuationPage["result"] | null }) {
  return (
    <>
      <p>The fiscal quarter whose figures are valued, such as 2025Q4.</p>
      {result && <p><strong>{result.fiscal_period}</strong> · {typed.trim() ? "yours" : "the latest filed"}</p>}
    </>
  );
}

/** What a setting is, in the first sentence of its meaning, the value used and where that came from. */
function SettingHint({ setting, model, typed, result }: { setting: string } & Used) {
  const used = usedSetting(setting, { model, typed, result });
  return (
    <>
      <p>{MEANINGS[model.name]?.settings[setting]?.split(/(?<=\.)\s/)[0]}</p>
      {used && <p>{used.value ? <><strong>{used.value}</strong> · {used.source}</> : "Not used in this valuation"}</p>}
    </>
  );
}

/** Asks for the yearly return the investor expects, in percent; the address keeps it as the fraction `discount`. */
function ExpectedReturn({ rate, years }: { rate: string; years: string }) {
  const { ticker } = useStock();
  const router = useRouter();
  const query = useSearchParams();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const percentage = Number(new FormData(event.currentTarget).get("return"));
    const next = new URLSearchParams(query.toString());
    next.set("model", RETURN_MODEL);
    next.set("discount", String(Number((percentage / 100).toFixed(6))));
    router.push(`${securityHref("stock", ticker, "valuation")}?${next}`);
  }

  const percentage = Number((Number(rate) * 100).toFixed(4));
  const horizon = Number(years);
  const until = Number.isInteger(horizon) && horizon > 0 ? `for the next ${horizon === 1 ? "year" : `${horizon} years`}` : "until the sale";
  return (
    <form className="expected-return" onSubmit={submit}>
      <label htmlFor="expected-return">Expected return</label>
      <span>
        <input id="expected-return" name="return" type="number" min="0" max="100" step="any" required
               defaultValue={Number.isFinite(percentage) ? percentage : ""} aria-describedby="expected-return-meaning" />{" "}
        % a year {until}
      </span>
      <button type="submit">Recalculate</button>
      <p id="expected-return-meaning" className="hint">
        What you want to earn each year by holding the stock. The value below is the most you can pay and still earn it.
      </p>
    </form>
  );
}

/** The inputs the value rests on: figures worked out for this company, and settings, saying which are defaults. */
function ValuesUsed({ steps, model, typed }: { steps: Step[]; model: ValuationModel; typed: Record<string, string> }) {
  function note(step: Step): string | null {
    if (step.key === "sale_pe") return step.formula;
    const source = step.key in model.params ? sourceOf(step.key, model, typed, step) : COMPANY;
    return source === COMPANY ? null : source;
  }
  // shown elsewhere: the limit in the sale P/E's note, Buffettology's return and years in the form above the value
  const elsewhere = model.name === RETURN_MODEL ? ["max_pe", "discount", "years"] : ["max_pe"];
  return (
    <section>
      <h2>Values used</h2>
      <Facts>
        {steps.filter(({ key }) => key && !elsewhere.includes(key)).map((step) => (
          <Fact key={step.key} label={step.label} note={note(step)}>{PLAIN.includes(step.key) ? step.shown_value : stepValue(step)}</Fact>
        ))}
      </Facts>
      <p className="hint">Defaults are the same for every company; change them, or any other setting, under Settings.</p>
    </section>
  );
}

function Result({ page: { result, quote }, model, typed }: { page: ValuationPage; model: ValuationModel; typed: Record<string, string> }) {
  const today = "error" in quote ? null : quote;
  const verdict = (text: string) => text.replace(/\.$/, "");
  return (
    <>
      <section className="worth" aria-label="Value per share">
        <div>
          <p className="muted">{model.label} value per share</p>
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

      <ValuesUsed steps={result.steps} model={model} typed={typed} />

      <div className="reading">
        {today?.assumes && <Assumes quote={{ ...today, assumes: today.assumes }} projection={result.projection} countsDividends={result.dividends.length > 0} />}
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
function Assumes({ quote, projection, countsDividends }: {
  quote: { price: number; verdict: string; assumes: string; growth: Record<"needed" | "own" | "past", number | null> | null };
  projection: ValuationPage["result"]["projection"];
  countsDividends: boolean; // false: the model leaves them out, so the return comes before them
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
  const rate = `${percent(projection.discount)} a year${countsDividends ? "" : " before dividends"}`;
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
          ? `Buy at ${dollars(quote.price)} and you earn ${rate} if ${pace}`
          : `${dollars(quote.price)} is a fair price at a ${percent(projection.discount)} discount rate if ${pace}`}{" "}
        for {projection.growth_years} year{projection.growth_years > 1 && "s"} from {projection.start_from}, then{" "}
        {projection.after}. {earns ? "Anything better earns you more, anything worse less." : "Anything better makes it cheap, anything worse expensive."}
        {growth.past !== null && " Past growth compares three-year medians of 10-K EPS, seven years apart."}
      </p>
    </section>
  );
}

const MAX_PE =
  "The highest P/E to sell at. Blank is the limit for the company's industry, set from the market value / earnings of its profitable US companies; a general one where there is none.";
const CONSENSUS =
  "Blank is analysts' expected EPS growth (Yahoo Finance, held to 0-20%) when valuing the latest period; for a past period, or a company analysts do not cover, it is";
const COST_OF_EQUITY =
  "the 10-year Treasury yield + beta (five years of monthly returns against the S&P 500, adjusted toward 1) x Premium, as of the period's end, or 9% when there are not enough prices";
const PREMIUM =
  "What investors ask for owning stocks over Treasury bonds (5% is Kroll's recommendation). Used only when Discount is blank.";

/** Each model in a sentence or two, and what each of its settings does. */
const MEANINGS: Record<string, { idea: string; settings: Record<string, string> } | undefined> = {
  buffett: {
    idea: "Buffettology treats the company's equity like a bond whose interest is its return on equity: the earnings it keeps earn that return again, so they grow. You collect the dividends and sell at the end. The first year's earnings are what today's equity earns at that return, or last year's EPS when a very high return would more than double it. Years that started with negative equity are left out. No taxes are taken off.",
    settings: {
      years: "How long you hold the stock before selling it.",
      discount: "The Expected return typed above the value: what you want to earn a year until the sale.",
      exit_pe: "The P/E you sell at. Blank uses the company's own low, median and high of up to ten fiscal years (year-end price / that year's EPS), none over Max P/E; the median gives the headline value. A typed one is used as it is, whatever Max P/E says.",
      max_pe: MAX_PE,
      growth: "How fast EPS grows a year at first. Blank is return on equity x the share of earnings kept, held to 0-20%.",
      growth_years: "The last year EPS still grows at the full Growth rate (year 1 is the starting EPS); after it, growth slows toward Final growth. Set to Years or more, it never slows. Growth compounds, so this moves a fast grower's value a lot: EPS growing 20% a year from year 1 to year 15 ends up 13 times as large.",
      final_growth: "The growth rate reached in the last year, once Growth years are over. Not used when growth never slows, or is already lower.",
      payout: "The share of earnings paid out as dividends; the rest is kept and feeds growth. Blank is the last fiscal year's, or the whole record's when that year was a loss, or paid out more than it earned on unusually weak earnings.",
    },
  },
  dcf: {
    idea: "The DCF adds up the cash the whole business is expected to produce, in today's money, then adds its cash and subtracts its debt. It starts from the last four quarters' free cash flow, with after-tax interest added back.",
    settings: {
      years: "How many years of cash flow are projected one by one.",
      growth: `How fast free cash flow grows in the first year. ${CONSENSUS} 9%.`,
      decline: "How much growth shrinks each year: at 5%, a growth of 20% is followed by 19%.",
      discount: `The yearly return lenders and shareholders require together (WACC). Blank blends the after-tax cost of debt with the cost of equity: ${COST_OF_EQUITY}.`,
      premium: PREMIUM,
      terminal_growth: "Growth forever after the projected years and any Fade. It must be below Discount.",
      fade: "How many more years growth takes to slide down to Terminal growth; 0 drops it there at once.",
    },
  },
  pe: {
    idea: "The P/E model grows the company's average EPS of the last three years, sells at its median P/E of the last five years, and brings that price back to today. For a fast grower the average is stricter than it looks. Dividends are left out.",
    settings: {
      years: "How many years EPS grows before the sale.",
      max_pe: MAX_PE,
      growth: `How fast EPS grows a year. ${CONSENSUS} the company's own past growth (also held to 0-20%), or 9% when that cannot be measured.`,
      discount: `The yearly return you require. Blank is the cost of equity: ${COST_OF_EQUITY}.`,
      premium: PREMIUM,
    },
  },
};


/** What says which settings a valuation used: the model, what was typed and, once worked out, the result. */
interface Used {
  model: ValuationModel;
  typed: Record<string, string>;
  result: ValuationPage["result"] | null;
}

const COMPANY = "company specific";
const INDUSTRY = "industry specific";
/** Settings that some valuations do without: used only when the result has their step. */
const OPTIONAL = ["premium", "final_growth", "max_pe"];

const settingValue = (key: string, value: string | number) =>
  Number.isFinite(Number(value)) ? (PLAIN.includes(key) ? String(value) : percent(Number(value))) : null;

/** Where a setting's value came from: typed, the default for every company, its industry or its own figures. */
function sourceOf(key: string, model: ValuationModel, typed: Record<string, string>, step?: Step): string {
  const text = typed[key].trim();
  const standard = model.params[key];
  if (text && Number(text) !== standard) return standard === null ? "yours" : `yours, default ${settingValue(key, standard)}`;
  if (standard !== null || step?.fallback) return "default";
  return key === "max_pe" ? INDUSTRY : COMPANY;
}

/** The value used for a setting (null: this valuation does without it) and its source; null while that is not known. */
function usedSetting(key: string, { model, typed, result }: Used): { value: string | null; source: string } | null {
  const step = result?.steps.find((step) => step.key === key);
  const source = sourceOf(key, model, typed, step);
  const setting = (name: string) => typed[name].trim() || model.params[name];
  // growth that never slides, though its years end before the sale, is at or below the final growth already
  const steady = key === "growth_years" && Number(setting(key)) < Number(setting("years"))
    && !result?.steps.some((step) => step.key === "final_growth");
  if (result && ((!step && OPTIONAL.includes(key)) || steady)) return { value: null, source };
  const given = setting(key);
  if (given !== null) {
    const value = settingValue(key, given);
    return value === null ? null : { value, source };
  }
  if (!result) return null;
  if (key === "exit_pe") return { value: result.scenarios.map((scenario) => scenario.label).join("; "), source };
  return step ? { value: PLAIN.includes(key) ? String(step.shown_value) : stepValue(step), source } : null;
}

/** Every setting in a bullet: the value used for this company, and what it does. */
function Assumptions({ model, typed, result }: Used) {
  const meaning = MEANINGS[model.name];
  if (!meaning) return null;
  return (
    <details className="hint">
      <summary>What the assumptions mean</summary>
      <p>{meaning.idea}</p>
      <ul>
        {Object.keys(model.params).map((key) => {
          const used = usedSetting(key, { model, typed, result });
          return (
            <li key={key}>
              <strong>
                {key === "discount" && model.name === RETURN_MODEL ? "Expected return" : label(key)}
                {used?.value && `: ${used.value}`}
              </strong>
              {used && ` (${used.value ? used.source : "not used in this valuation"})`}
              <br />
              {meaning.settings[key]}
            </li>
          );
        })}
      </ul>
      <p>Type rates as fractions: 0.12 is 12%.</p>
    </details>
  );
}
