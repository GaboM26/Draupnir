"""Price / earnings (P/E) model.

The method, step by step (names match the code below):

  1. Earnings per share over the last year (trailing twelve months):
         ttm_eps = sum of the latest 4 quarterly diluted EPS figures

  2. The company's typical P/E: for every quarter in the five years up to the period end,
         pe_ratio[q] = price on that quarter's end date / ttm_eps as of that quarter
         typical_pe  = median of pe_ratio[q]
     Quarters whose trailing EPS is zero or negative (a loss year) have no meaningful P/E and are
     skipped, as are quarters without four consecutive reported quarters behind them.

  3. Project EPS forward at a constant growth rate:
         eps[0] = ttm_eps
         eps[y] = eps[y - 1] * (1 + growth_rate)                       for y = 1 .. years

  4. Price in `years` years if the stock trades at its typical P/E, discounted back to today:
         future_value    = eps[years] * typical_pe
         value_per_share = future_value / (1 + discount_rate) ** years

Every intermediate amount is rounded to cents, at the same points as listed, so results can be
reproduced by hand from the step table the model returns.

Earnings are reported (trailing) figures from SEC filings, not analysts' forward estimates; the
growth rate is the forward-looking assumption. When growth equals the discount rate, steps 3-4
cancel and the value is simply ttm_eps * typical_pe.

Known flaw (see CLAUDE.md): PRICE-SPLIT, historical prices are split-adjusted but EPS is as
reported, so step 2 is off for quarters before a stock split.
"""

from collections.abc import Mapping
from statistics import median

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.valuation import Step, ValuationResult
from draupnir.services.valuation.base import PriceLookup, ValuationModel, cents, parse_data_date, period_end

EPS_DILUTED = "EPS (Diluted)"   # income statement line, by display name (services/tag_map.csv)
HISTORY_YEARS = 5               # how far back step 2 looks
TTM_QUARTERS = 4
MAX_YEAR_SPAN_DAYS = 300        # first to last end date of four consecutive quarters is ~273 days


class PeModel(ValuationModel):
    name = "pe"
    label = "Price / Earnings"

    def default_params(self) -> dict[str, float]:
        return {
            "years": 5,         # projection horizon
            "growth": 0.09,     # annual EPS growth
            "discount": 0.09,   # required annual return
        }

    def calculate(
        self,
        ticker: str,
        fiscal_period: str,
        financials: pd.DataFrame,
        price: PriceLookup,
        params: Mapping[str, float],
    ) -> ValuationResult:
        years = int(params["years"])
        growth_rate = params["growth"]
        discount_rate = params["discount"]
        if years < 1:
            raise AnalysisError("Project at least one year.")

        quarters, found_period, end = read_eps_history(financials, fiscal_period)
        price_date = parse_data_date(end)
        current_price = cents(price(ticker, price_date))
        steps = []

        # Step 1: trailing-twelve-month EPS at the period end (quarters is newest first).
        ttm_eps = trailing_eps(quarters, 0)
        if ttm_eps is None:
            raise AnalysisError(f"Diluted EPS is not reported for each of the four quarters to {found_period}.")

        # Step 2: historical P/E, one ratio per quarter, each on that quarter's trailing EPS.
        window_start = f"{int(end[:4]) - HISTORY_YEARS}{end[4:]}"   # same month and day, five years earlier
        pe_ratios = []
        for position, quarter in enumerate(quarters.itertuples()):
            if quarter.data_date < window_start:
                break
            quarter_ttm = trailing_eps(quarters, position)
            if quarter_ttm is None or quarter_ttm <= 0:
                continue
            quarter_price = price(ticker, parse_data_date(quarter.data_date))
            pe_ratio = cents(quarter_price / quarter_ttm)
            pe_ratios.append(pe_ratio)
            steps.append(Step(
                f"{quarter.fy}{quarter.fq} P/E", pe_ratio,
                f"{cents(quarter_price)} (price) / {quarter_ttm} (EPS, 4 quarters to {quarter.fy}{quarter.fq})",
            ))
        if not pe_ratios:
            raise AnalysisError(f"No quarter in the five years to {found_period} has positive trailing EPS; no P/E history.")
        typical_pe = cents(median(pe_ratios))
        steps.append(Step("Median P/E", typical_pe, f"median of {len(pe_ratios)} quarters"))

        # Step 3: project EPS.
        steps.append(Step(
            "EPS, last 12 months (year 0)", ttm_eps,
            " + ".join(str(v) for v in quarters["value"].iloc[:TTM_QUARTERS]) + " (latest 4 quarters' diluted EPS)",
        ))
        eps = ttm_eps
        for year in range(1, years + 1):
            previous_eps = eps
            eps = cents(previous_eps * (1 + growth_rate))
            steps.append(Step(f"EPS, year {year}", eps, f"{previous_eps} * (1 + {growth_rate})"))

        # Step 4: future price at the median P/E, discounted to today.
        future_value = cents(eps * typical_pe)
        value_per_share = cents(future_value / (1 + discount_rate) ** years)
        steps.append(Step(f"Value in {years} years", future_value, f"{eps} (EPS) * {typical_pe} (median P/E)"))
        steps.append(Step("Present value", value_per_share, f"{future_value} / (1 + {discount_rate})^{years}"))

        return ValuationResult(self.name, ticker, found_period, price_date, current_price, value_per_share, tuple(steps))


def read_eps_history(financials: pd.DataFrame, fiscal_period: str) -> tuple[pd.DataFrame, str, str]:
    """Quarterly diluted EPS rows up to the period end, one per quarter, newest first.

    Returns (rows, fiscal period found, period end as YYYYMMDD).
    """
    year, quarter = split_fiscal_period(fiscal_period)
    income = financials[(financials["qtrs"] == "0") & (financials["stmt"] == "IS")]
    end = period_end(income, year, quarter)
    first_row_on_end_date = income[income["data_date"] == end].iloc[0]
    found_period = f"{first_row_on_end_date['fy']}{first_row_on_end_date['fq']}"

    eps = income[(income["tag_renamed"] == EPS_DILUTED) & (income["data_date"] <= end) & income["value"].notna()]
    eps = eps.sort_values("data_date", ascending=False, kind="stable").drop_duplicates("data_date")
    if eps.empty or eps["data_date"].iloc[0] != end:
        raise AnalysisError(f"No quarterly diluted EPS loaded for {found_period}.")
    return eps.reset_index(drop=True), found_period, end


def trailing_eps(quarters: pd.DataFrame, position: int) -> float | None:
    """Sum of the four quarters' EPS ending at `quarters` row `position` (newest-first rows), or None
    when fewer than four consecutive quarters are reported."""
    window = quarters.iloc[position:position + TTM_QUARTERS]
    if len(window) < TTM_QUARTERS:
        return None
    span = (parse_data_date(window["data_date"].iloc[0]) - parse_data_date(window["data_date"].iloc[-1])).days
    if span > MAX_YEAR_SPAN_DAYS:
        return None
    return cents(float(window["value"].sum()))
