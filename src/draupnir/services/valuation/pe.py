"""Price / earnings (P/E) model, on Benjamin Graham's average earnings.

Graham valued a company on its normal earning power, the average of several years, not one year's
figure, which a boom, a one-off charge or a loss can distort (The Intelligent Investor, ch. 12 and 14;
his P/E test uses the average of the past three years). The method, step by step (names match the
code below):

  1. Average annual EPS over the last three years:
         eps_year[k]  = sum of the 4 quarterly diluted EPS figures in year k back from the period end
         average_eps  = (eps_year[0] + eps_year[1] + eps_year[2]) / 3
     With fewer than three years of consecutive quarters reported, the longest available (2, then 1).
     An average of zero or less (a loss) gives no earnings-based value.

  2. The company's typical P/E: for every quarter in the five years up to the period end,
         pe_ratio[q] = price on that quarter's end date / average_eps as of that quarter
         typical_pe  = median of pe_ratio[q]
     on the same number of years as step 1. Quarters whose average EPS is zero or less, or without
     enough consecutive quarters behind them, are skipped.
     No sale is assumed at over `max_pe` times earnings; left blank, the industry's limit
     (services/industry.pe_limit: software 35, banks 13):
         sale_pe     = min(typical_pe, max_pe)

  3. EPS growth. Given as a parameter, or, when left blank, analysts' expected EPS growth for the
     latest period (services/valuation/base.consensus_growth: their five-year rate, else next fiscal
     year's estimate against the last reported year, annualized), held between 0% and 20%. For a past
     period, or with no usable estimate, from the company's history as Graham measured it: annual
     (10-K) diluted EPS, three-year medians at both ends of ten fiscal years, t being the latest
     fiscal year ending by the period end:
         growth_rate = (median EPS FY t-2..t / median EPS FY t-9..t-7) ** (1/7) - 1
     (the two windows are centred seven years apart; the median, so one year's one-off charge does not
     move a window), held between 0% and 20%: past growth rarely
     lasts, and Graham warned against projecting high rates. When it cannot be measured (a fiscal
     year missing, or a loss in the earlier window), 9%.

  4. Project EPS forward:
         eps[0] = average_eps
         eps[y] = eps[y - 1] * (1 + growth_rate)                       for y = 1 .. years

  5. Price in `years` years if the stock trades at its typical P/E, or the limit, discounted back to today:
         future_value    = eps[years] * sale_pe
         value_per_share = future_value / (1 + discount_rate) ** years
     `discount_rate` left blank is the CAPM cost of equity as of the period end, as in the DCF
     (services/valuation/base.capm_discount); 9% when there are not enough prices.

Every intermediate amount is rounded to cents (the growth rate to 0.01%), at the same points as
listed, so results can be reproduced by hand from the step table the model returns.

Earnings and the P/E history are reported figures from SEC filings, restated for stock splits
(services/ingest.py); the growth rate is the forward-looking input.
"""

from collections.abc import Mapping
from dataclasses import replace
from statistics import median

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Caution, Projection, Step, ValuationResult
from draupnir.services.eps import QUARTERS_PER_YEAR, annual_eps, average, measured_growth, read_eps_history
from draupnir.services.growth import held
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup
from draupnir.services.valuation.base import (EQUITY_RISK_PREMIUM, ValuationModel, capm_discount, consensus_growth, dollars, growth_step,
                                             limited_from, past_eps_growth, sale_pe_limit, sale_pe_step, whole_years)
from draupnir.utils.helpers import cents, parse_data_date

AVERAGE_YEARS = 3               # Graham's average earnings
HISTORY_YEARS = 5               # how far back step 2 looks
FALLBACK_GROWTH = 0.09


class PeModel(ValuationModel):
    name = "pe"
    label = "Price / Earnings"
    blank = {"max_pe": "industry's", "growth": "analysts' consensus", "discount": "CAPM"}

    def default_params(self) -> dict[str, float | None]:
        return {
            "years": 5,         # projection horizon
            "max_pe": None,     # highest P/E to sell at; None = the industry's
            "growth": None,     # annual EPS growth; None = analysts' consensus, else history (step 3)
            "discount": None,   # required annual return; None = CAPM cost of equity, else 9%
            "premium": EQUITY_RISK_PREMIUM,  # equity risk premium for CAPM
        }

    def calculate(
        self,
        ticker: str,
        fiscal_period: str,
        financials: pd.DataFrame,
        price: PriceLookup,
        params: Mapping[str, float | None],
        consensus: ConsensusLookup | None = None,
        capm: CapmLookup | None = None,
        sic: int | None = None,
    ) -> ValuationResult:
        years = whole_years(params, "years")
        if years < 1:
            raise AnalysisError("Project at least one year.")
        max_pe, max_pe_step = sale_pe_limit(params, sic)

        quarters, found_period, end = read_eps_history(financials, fiscal_period)
        price_date = parse_data_date(end)
        current_price = cents(price(ticker, price_date))
        discount_rate, discount_steps, warnings = capm_discount(ticker, price_date, params, capm)
        steps = []

        # Step 1: average annual EPS over the last three years (or the longest available).
        span = next((n for n in range(AVERAGE_YEARS, 0, -1) if annual_eps(quarters, 0, n) is not None), None)
        if span is None:
            raise AnalysisError(f"Diluted EPS is not reported for each of the four quarters to {found_period}.")
        average_eps = average(annual_eps(quarters, 0, span))
        if average_eps <= 0:
            raise AnalysisError(f"Average diluted EPS over the {_years(span)} to {found_period} is {average_eps} "
                                "(a loss); an earnings-based value is not meaningful.")

        # Step 2: historical P/E, one ratio per quarter, each on that quarter's average EPS.
        window_start = f"{int(end[:4]) - HISTORY_YEARS}{end[4:]}"   # same month and day, five years earlier
        pe_ratios = []
        for position, quarter in enumerate(quarters.itertuples()):
            if quarter.data_date < window_start:
                break
            yearly = annual_eps(quarters, position, span)
            if yearly is None or average(yearly) <= 0:
                continue
            quarter_eps = average(yearly)
            quarter_price = price(ticker, parse_data_date(quarter.data_date))
            pe_ratio = cents(quarter_price / quarter_eps)
            pe_ratios.append(pe_ratio)
            steps.append(Step(
                f"{quarter.fy}{quarter.fq} P/E", pe_ratio,
                f"{cents(quarter_price)} (price) / {quarter_eps} (average EPS, {_years(span)} to {quarter.fy}{quarter.fq})",
            ))
        if not pe_ratios:
            raise AnalysisError(f"No quarter in the five years to {found_period} has positive average EPS; no P/E history.")
        typical_pe = cents(median(pe_ratios))
        steps.append(Step("Median P/E", typical_pe, f"median of {len(pe_ratios)} quarters"))
        steps.append(max_pe_step)
        sale_pe, limited = min(typical_pe, max_pe), limited_from(typical_pe, max_pe)
        steps.append(sale_pe_step(sale_pe, typical_pe))
        if limited:
            warnings.append(Caution(
                f"Sale limited to {max_pe} times earnings",
                f"The median past P/E is {typical_pe}; the sale is limited to {max_pe} times earnings "
                f"({max_pe_step.formula}). Type a max P/E to use your own."))

        # Step 3: growth rate.
        if params["growth"] is None:
            growth_rate, how = consensus_growth(ticker, financials, end, consensus)
            if growth_rate is None:
                growth_rate, history = historical_growth(financials, end)
                steps.append(replace(history, formula=f"{history.formula} (history used: {how})"))
            else:
                steps.append(growth_step(growth_rate, how))
        else:
            growth_rate = params["growth"]
            steps.append(growth_step(growth_rate, "given"))

        # Step 4: project EPS.
        yearly = annual_eps(quarters, 0, span)
        ends = [quarters["fy"].iloc[k * QUARTERS_PER_YEAR] + quarters["fq"].iloc[k * QUARTERS_PER_YEAR] for k in range(span)]
        steps.append(Step(
            f"Average EPS, {_years(span)} (year 0)", average_eps,
            f"({' + '.join(str(v) for v in yearly)}) / {span} (diluted EPS, 4 quarters to {', '.join(ends)})", key="first_eps",
        ))
        eps = average_eps
        for year in range(1, years + 1):
            previous_eps = eps
            eps = cents(previous_eps * (1 + growth_rate))
            steps.append(Step(f"EPS, year {year}", eps, f"{previous_eps} * (1 + {growth_rate})"))

        # Step 5: future price at the median P/E (or the limit), discounted to today.
        future_value = cents(eps * sale_pe)
        value_per_share = cents(future_value / (1 + discount_rate) ** years)
        steps.extend(discount_steps)
        steps.append(Step("Years until the sale", years, key="years"))
        steps.append(Step(f"Value in {years} years", future_value, f"{eps} (EPS) * {sale_pe} (median P/E{limited})"))
        steps.append(Step("Present value", value_per_share, f"{future_value} / (1 + {discount_rate})^{years}"))

        # What a price assumes: the growth in step 4 at which step 5's value equals it.
        last_year = annual_eps(quarters, 0, 1)
        start_from = f"${average_eps:,.2f}, the average of the {_years(span)}" if span > 1 else f"${average_eps:,.2f} over the last year"
        if span > 1 and last_year:
            start_from += f" ({dollars(last_year[0])} over the last four quarters)"
        projection = Projection(
            "EPS", average_eps, start_from, years, years, discount_rate, 0.0, sale_pe,
            f"a sale at {sale_pe} times earnings", past_eps_growth=past_eps_growth(financials, end))
        return ValuationResult(self.name, ticker, found_period, price_date, current_price, value_per_share, tuple(steps),
                               tuple(warnings), projection=projection)


def historical_growth(financials: pd.DataFrame, end: str) -> tuple[float, Step]:
    """Step 3's historical growth rate and the step showing it: the measured rate held to GROWTH_LIMITS, or
    FALLBACK_GROWTH when it cannot be measured."""
    measured, how = measured_growth(financials, end)
    if measured is None:
        return FALLBACK_GROWTH, growth_step(FALLBACK_GROWTH, f"{FALLBACK_GROWTH} (default): {how}", fallback=True)
    rate, how = held(measured, how)
    return rate, growth_step(rate, how)


def _years(n: int) -> str:
    return "last year" if n == 1 else f"last {n} years"
