"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { dollars, number } from "@/lib/format";
import { withParam } from "@/lib/params";
import type { Criterion, GrahamCategory, GrahamPage, MarginOfSafety, Outcome } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import Badge, { type Tone, Verdict } from "../Badge";
import Facts, { Fact } from "../Facts";
import { useStock } from "./StockShell";
import { WarrantFacts } from "./WarrantFacts";

const TONES: Record<Outcome, Tone> = { Pass: "pass", Fail: "fail", "Not enough data": "neutral", "Not applicable": "neutral" };
const OutcomeBadge = ({ outcome }: { outcome: Outcome }) => <Badge tone={TONES[outcome]}>{outcome}</Badge>;

const signed = (value: number, digits: number) => `${value >= 0 ? "+" : ""}${number(value, digits)}`;

export default function Graham() {
  const { ticker } = useStock();
  const query = useSearchParams();
  const margin = query.get("margin") === "past5" ? "past5" : "past10";
  const investor = query.get("investor") === "enterprising" ? "enterprising" : "defensive";
  const [state, retry] = useApi<GrahamPage>("graham", { ticker, margin });
  return (
    <>
      <p className="hint">
        Benjamin Graham&apos;s criteria for the defensive and the enterprising investor (<cite>The Intelligent Investor</cite>,
        chapters 14 and 15), applied to the latest fiscal year.
      </p>
      <Answer state={state} retry={retry} loading="Rating…">
        {({ rating, listing_note }) => (
          <>
            <Facts>
              <Fact label="Graham grade" note={`FY${rating.fiscal_year}`}>{rating.grade}</Fact>
              <Fact label="Price today" note={rating.price_date}>
                {rating.current_price === null ? "n/a" : dollars(rating.current_price)}
              </Fact>
              <WarrantFacts warrants={rating.warrants} />
              <Fact label="Fiscal years loaded">
                {rating.years_loaded.length ? `${rating.years_loaded[0]}–${rating.years_loaded.at(-1)}` : "none"}
              </Fact>
              <Fact label="Listed since" note={rating.listing ? undefined : listing_note}>
                {rating.listing
                  ? `${rating.listing.records_start_before_listing ? "before " : ""}${rating.listing.first_trade_date}`
                  : "n/a"}
              </Fact>
            </Facts>
            <nav className="switch" aria-label="Investor">
              {(["defensive", "enterprising"] as const).map((key) => (
                <Link
                  key={key}
                  href={withParam(query, "investor", key === "defensive" ? null : key)}
                  scroll={false}
                  aria-current={investor === key ? "true" : undefined}
                >
                  {rating[key].name} <OutcomeBadge outcome={rating[key].quality_outcome} />
                </Link>
              ))}
            </nav>
            <Category category={rating[investor]} />
            <section>
              <h2>Growth formula (1974)</h2>
              <p>
                <strong>
                  {rating.growth_value.value === null ? "Not computable" : `${dollars(rating.growth_value.value)} a share`}
                </strong>{" "}
                {rating.growth_value.verdict && <Verdict text={rating.growth_value.verdict} />}
              </p>
              <p className="formula">{rating.growth_value.formula}</p>
              {rating.growth_value.growth && <p className="formula">Growth: {rating.growth_value.growth}</p>}
              <p className="hint">
                EPS × (8.5 + 2g) × 4.4 / Y: 8.5 is the P/E of a company with no growth, g the annual growth rate (%), 4.4 the
                Aaa corporate bond yield when Graham set the formula and Y today&apos;s (<cite>The Intelligent Investor</cite>,
                ch. 11). He meant expected growth; here g is the past ten years&apos; EPS growth, held to 0–20%.
              </p>
            </section>
            {rating.margin_of_safety && <Margin ms={rating.margin_of_safety} rating={rating} />}
            <h2>Notes</h2>
            <ul className="hint">
              {rating.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
              <li>
                Criteria follow GrahamValue&apos;s quick reference: $500 million minimum sales (Graham&apos;s $100 million
                adjusted for inflation), earnings growth over ten years on three-year medians, and enterprising earnings
                growth compared with four years earlier. The NCAV (net-net) grade is not computed.
              </li>
            </ul>
          </>
        )}
      </Answer>
    </>
  );
}

function Category({ category: c }: { category: GrahamCategory }) {
  return (
    <section>
      <h2>{c.name} investor</h2>
      <Criteria title="Quality (decides the grade)" criteria={c.quality} />
      <Criteria title="Price" criteria={c.price} outcome={c.price_outcome} />
      <p>
        {c.intrinsic_value_name}:{" "}
        <strong>{c.intrinsic_value === null ? "not computable" : dollars(c.intrinsic_value)}</strong>{" "}
        {c.verdict && <Verdict text={c.verdict} />}
      </p>
      <p className="formula">{c.intrinsic_value_formula}</p>
    </section>
  );
}

function Criteria({ title, criteria, outcome }: { title: string; criteria: Criterion[]; outcome?: Outcome }) {
  return (
    <>
      <h3>
        {title} {outcome && <OutcomeBadge outcome={outcome} />}
      </h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Criterion</th>
              <th scope="col">Benchmark</th>
              <th scope="col">Observed</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {criteria.map((c) => (
              <tr key={c.number}>
                <th scope="row">
                  <small>{c.number}</small> {c.rule}
                </th>
                <td>{c.benchmark}</td>
                <td>{c.observed}</td>
                <td>
                  <OutcomeBadge outcome={c.outcome} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Margin({ ms, rating }: { ms: MarginOfSafety; rating: GrahamPage["rating"] }) {
  const query = useSearchParams();
  const pct = (value: number | null, digits = 2) => number(value === null ? null : value * 100, digits);
  return (
    <section>
      <h2>Margin of safety</h2>
      <nav className="switch" aria-label="Earning power">
        <Link href={withParam(query, "margin", null)} scroll={false} aria-current={ms.basis === "past10" ? "true" : undefined}>
          Past 10 years&apos; EPS (Graham)
        </Link>
        <Link href={withParam(query, "margin", "past5")} scroll={false} aria-current={ms.basis === "past5" ? "true" : undefined}>
          Past 5 years&apos; EPS
        </Link>
      </nav>
      {ms.margin === null || ms.ten_year_margin === null ? (
        <p>Not measurable: {ms.reason}</p>
      ) : (
        <>
          <p>
            <strong>{signed(ms.margin * 100, 2)} points a year</strong> ({signed(ms.ten_year_margin * 100, 0)}% of the price
            over ten years):{" "}
            {ms.margin > 0
              ? "earning power is above the bond rate."
              : "bonds earn more than the stock's earning power, so there is no margin of safety."}
          </p>
          <p className="formula">
            {pct(ms.earnings_yield)}% earnings yield = {number(ms.earning_power)} ({ms.basis_text}) / ${number(ms.price)}{" "}
            (price)
            <br />− {pct(ms.bond_yield)}% (Moody&apos;s Aaa yield, {ms.bond_date})
          </p>
        </>
      )}
      {ms.target_price !== null && (
        <>
          <p>
            <strong>Price for Graham&apos;s margin of safety: {dollars(ms.target_price)}</strong> (P/E {number(ms.target_pe, 1)}{" "}
            on earning power), the highest price that leaves {pct(ms.target_margin, 0)} points a year above the bond rate,
            about {pct(ms.target_margin * 10, 0)}% of the price over ten years. <TargetGap ms={ms} rating={rating} />
          </p>
          <p className="formula">
            {dollars(ms.target_price)} = {number(ms.earning_power)} / ({pct(ms.bond_yield)}% + {pct(ms.target_margin, 0)}%)
          </p>
        </>
      )}
      <p className="hint">
        The earning power on the price paid, above the going rate for high-grade bonds. Graham&apos;s example: 9% earned on the
        price against 4% on bonds leaves 5 points a year, about 50% of the price over ten years (<cite>The Intelligent
        Investor</cite>, ch. 20). He judged earning power on the record of 7–10 years.
      </p>
    </section>
  );
}

/** Where today's price stands against the target price, and the target as a quoted price when there are warrants. */
function TargetGap({ ms, rating }: { ms: MarginOfSafety; rating: GrahamPage["rating"] }) {
  const warrants = rating.warrants?.adjusted_price != null ? rating.warrants : null;
  const gap = ms.target_gap === null ? null : number(Math.abs(ms.target_gap) * 100, 1);
  return (
    <>
      {ms.target_gap !== null && (
        <>
          Today&apos;s {warrants && "warrant-adjusted "}price is{" "}
          {gap === "0.0" ? "at it." : `${gap}% ${ms.target_gap > 0 ? "below" : "above"} it.`}{" "}
        </>
      )}
      {warrants &&
        (rating.target_quoted_price !== null
          ? `As a quoted price: ${dollars(rating.target_quoted_price)} (less ${dollars(warrants.per_share ?? 0)} of warrants per share at today's warrant value).`
          : `No quoted price leaves the margin: the warrants alone are worth ${dollars(warrants.per_share ?? 0)} per share at today's value.`)}
    </>
  );
}
