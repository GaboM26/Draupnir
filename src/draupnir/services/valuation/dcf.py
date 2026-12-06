"""Discounted cash flow (DCF) model.

The method, step by step (names match the code below):

  1. Free cash flow over the last year (trailing twelve months: the latest four reported quarters):
         fcf[0] = operating_cash_flow - capital_expenditures       (each summed over the four quarters)

  2. Project it forward. Growth starts at `growth_rate` and shrinks by `growth_decline` each year.
     `growth_rate` left blank is analysts' expected EPS growth for the latest period
     (services/valuation/base.consensus_growth), else 9%:
         growth_in_year[y] = growth_rate * (1 - growth_decline) ** (y - 1)
         fcf[y]            = fcf[y - 1] * (1 + growth_in_year[y])          for y = 1 .. years

  3. Discount each projected year back to today:
         present_value[y] = fcf[y] / (1 + discount_rate) ** y
     `discount_rate` left blank is the CAPM cost of equity as of the period end (services/market.py):
         discount_rate = risk_free + adjusted_beta * premium
     with the 10-year Treasury yield, beta over the five years before the period end, and `premium`
     (default 5%, Kroll's recommended US equity risk premium); 9% when there are not enough prices.

  3b. Fade (`fade` years, 0 = none): after the horizon, growth slides in equal steps from the last
     projected year's rate down to `terminal_growth`, instead of dropping to it at once. With
     last = years + fade:
         growth_in_year[years + k] = growth_in_year[years]
                                     - (growth_in_year[years] - terminal_growth) * k / (fade + 1)   for k = 1 .. fade
     fcf and present_value as in steps 2 and 3; their present values are shown as one line,
         post_horizon_present_value = sum(present_value[years + 1 .. last])

  4. Terminal value: everything after the last year (projected or faded), as a growing perpetuity:
         terminal_value         = fcf[last] * (1 + terminal_growth) / (discount_rate - terminal_growth)
         terminal_present_value = terminal_value / (1 + discount_rate) ** last

  5. Company value and value per share:
         company_value   = sum(present_value) + terminal_present_value + cash - long_term_debt
         value_per_share = company_value / shares_outstanding

  6. Alternative ("exit multiple"): replace the terminal value with 12 x the last year's present value:
         exit_company_value = present_value[last] * 12 + sum(present_value) + cash - long_term_debt

Every intermediate amount is rounded to cents, at the same points as listed, so results can be
reproduced by hand from the step table the model returns.

Cash, debt and shares are as of the period end. Everything starts from reported (trailing) figures;
the growth rates are the forward-looking inputs.

Known flaws, kept until the fix pass (see CLAUDE.md):
  CAPEX-TAGS  the capex line items include non-cash and net-of-proceeds concepts.
  TAG-OR      line-item matching only checks the statement for the first name in each list.
"""

from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.valuation import PERCENT, SHARES_MILLIONS, USD_MILLIONS, Step, ValuationResult
from draupnir.services import market
from draupnir.services.valuation.base import (CapmLookup, ConsensusLookup, PriceLookup, ValuationModel, cents, consensus_growth,
                                             growth_step, millions as m, parse_data_date, period_end, whole_number)

EXIT_MULTIPLE = 12
FALLBACK_GROWTH = 0.09       # year-1 growth when none is given and analysts give none
FALLBACK_DISCOUNT = 0.09     # discount rate when none is given and CAPM has no prices
QUARTERS_PER_YEAR = 4
MAX_YEAR_SPAN_DAYS = 300   # first to last end date of four consecutive quarters is ~273 days

# --- Which statement lines feed the model -------------------------------------------------------
# Lines are matched by display name: our curated name from services/tag_map.csv when there is one,
# otherwise the SEC tag split into words. Where several names are listed, the first row found wins.

CASH = "Cash And Cash Equivalents"                                  # balance sheet
CASH_END_OF_PERIOD = "Cash And Cash Equivalents (End Of Period)"    # cash flow statement, used if the above is missing

LONG_TERM_DEBT = (                                                  # balance sheet
    "Long-Term Debt (Non-current)",
    "Unsecured Long Term Debt",
    "Long Term Debt And Capital Lease Obligations",
    "Long Term Debt And Capital Lease Obligations Including Current Maturities",
    "Long Term Debt",
    "Long Term Debt And Finance Leases (Non-current)",
    "Debt And Capital Lease Obligations",                           # all debt, current included: last resort
)

OPERATING_CASH_FLOW = (                                             # cash flow statement
    "Cash From Operating Activities",
    "Net Cash Provided By Used In Continuing Operations",
    "Net Cash Provided By Used In Operating Activities Continuing Operations",
)

# KNOWN-BUG(CAPEX-TAGS): "Incurred But Not Yet Paid" is not a cash payment, and "Net" /
# "Payments For Proceeds" items are net of asset sales. Only cash spent on assets belongs here.
CAPITAL_EXPENDITURES = (                                            # cash flow statement
    "Capital Expenditures",
    "Capital Expenditures Incurred But Not Yet Paid",
    "Payments To Acquire Productive Assets",
    "Capital Expenditures Net",
    "Payments For Proceeds From Productive Assets",
    "Payments To Acquire Machinery And Equipment",
    "Capital Expenditures Development Redevelopment",
    "Payments For Capital Improvements",
)

SHARES_OUTSTANDING = "Shares Outstanding"                           # balance sheet


@dataclass(frozen=True)
class DcfInputs:
    """The five figures the model takes from the company's statements, plus where they came from."""

    fiscal_period: str          # e.g. "2010Q3"
    period_end: str             # YYYYMMDD; the price is taken on this date
    cash: float
    long_term_debt: float
    operating_cash_flow: float  # trailing twelve months
    capital_expenditures: float # trailing twelve months
    shares_outstanding: float
    ttm_formulas: tuple[str, str] = ("", "")   # how the two sums were formed, for the step table


class DcfModel(ValuationModel):
    name = "dcf"
    label = "Discounted Cash Flow"

    def default_params(self) -> dict[str, float | None]:
        return {
            "years": 5,               # projection horizon
            "growth": None,           # free cash flow growth in year 1; None = analysts' consensus, else 9%
            "decline": 0.05,          # each later year's growth is this fraction lower than the year before
            "discount": None,         # required annual return; None = CAPM cost of equity, else 9%
            "premium": market.EQUITY_RISK_PREMIUM,  # equity risk premium for CAPM
            "terminal_growth": 0.025, # growth forever after the horizon; must be below `discount`
            "fade": 0,                # years after the horizon over which growth slides to terminal_growth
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
    ) -> ValuationResult:
        years = whole_number(params, "years")
        growth_decline = params["decline"]
        terminal_growth = params["terminal_growth"]
        fade = whole_number(params, "fade")
        if years < 1:
            raise AnalysisError("Project at least one year.")
        if fade < 0:
            raise AnalysisError("Fade years cannot be negative.")

        inputs = read_inputs(financials, fiscal_period)
        price_date = parse_data_date(inputs.period_end)
        discount_rate, discount_steps = _discount_rate(ticker, price_date, params, capm)
        if discount_rate <= terminal_growth:
            raise AnalysisError(f"The discount rate ({discount_rate}) must exceed the terminal growth rate "
                                f"({terminal_growth}).")
        growth_rate, how = params["growth"], "given"
        if growth_rate is None:
            growth_rate, how = consensus_growth(ticker, financials, inputs.period_end, consensus)
            if growth_rate is None:
                growth_rate, how = FALLBACK_GROWTH, f"{FALLBACK_GROWTH} (default): {how}"
        current_price = cents(price(ticker, price_date))
        steps = [
            Step("Cash and cash equivalents", inputs.cash, unit=USD_MILLIONS),
            Step("Long-term debt", inputs.long_term_debt, unit=USD_MILLIONS),
            Step("Operating cash flow, last 12 months", inputs.operating_cash_flow, inputs.ttm_formulas[0], USD_MILLIONS),
            Step("Capital expenditures, last 12 months", inputs.capital_expenditures, inputs.ttm_formulas[1], USD_MILLIONS),
            Step("Shares outstanding", inputs.shares_outstanding, unit=SHARES_MILLIONS),
            growth_step(growth_rate, how),
            *discount_steps,
        ]

        # Step 1: trailing-twelve-month free cash flow.
        fcf = inputs.operating_cash_flow - inputs.capital_expenditures
        steps.append(Step("Year 0 free cash flow", fcf, f"{m(inputs.operating_cash_flow)} - {m(inputs.capital_expenditures)}", USD_MILLIONS))

        # Steps 2 and 3: grow, then discount, each projected year.
        present_values = []
        growth_in_year = growth_rate
        for year in range(1, years + 1):
            growth_in_year = growth_rate * (1 - growth_decline) ** (year - 1)
            previous_fcf = fcf
            fcf = cents(previous_fcf * (1 + growth_in_year))
            present_value = cents(fcf / (1 + discount_rate) ** year)
            present_values.append(present_value)
            steps.append(Step(
                f"Year {year} free cash flow", fcf,
                f"{m(previous_fcf)} * (1 + {growth_rate} * (1 - {growth_decline})^({year} - 1))", USD_MILLIONS,
            ))
            steps.append(Step(f"Year {year} present value", present_value, f"{m(fcf)} / (1 + {discount_rate})^{year}", USD_MILLIONS))

        # Step 3b: fade years, growth sliding to the terminal rate; one line for their present values.
        last = years + fade
        last_growth = growth_in_year
        fade_rates, fade_values = [], []
        for k in range(1, fade + 1):
            growth_in_year = round(last_growth - (last_growth - terminal_growth) * k / (fade + 1), 6)
            fcf = cents(fcf * (1 + growth_in_year))
            fade_rates.append(growth_in_year)
            fade_values.append(cents(fcf / (1 + discount_rate) ** (years + k)))
        if fade:
            present_values.extend(fade_values)
            steps.append(Step(
                f"Post year {years} present value", cents(sum(fade_values)),
                f"{' + '.join(m(v) for v in fade_values)} (years {years + 1}-{last}: growth "
                f"{', '.join(f'{r:.2%}' for r in fade_rates)}, sliding from {last_growth:.2%} to {terminal_growth:.2%}; "
                f"year {last} free cash flow {m(fcf)})", USD_MILLIONS,
            ))

        # Step 4: terminal value.
        terminal_value = cents(fcf * (1 + terminal_growth) / (discount_rate - terminal_growth))
        # Discounted over `last` periods, like the last year it grows from.
        terminal_present_value = cents(terminal_value / (1 + discount_rate) ** last)
        steps.append(Step(
            "Terminal value", terminal_value,
            f"{m(fcf)} * (1 + {terminal_growth}) / ({discount_rate} - {terminal_growth})", USD_MILLIONS,
        ))
        steps.append(Step("Terminal present value", terminal_present_value, f"{m(terminal_value)} / (1 + {discount_rate})^{last}", USD_MILLIONS))

        # Step 5: company value and value per share.
        sum_present_values = cents(sum(present_values) + terminal_present_value)
        company_value = cents(sum_present_values + inputs.cash - inputs.long_term_debt)
        value_per_share = company_value / inputs.shares_outstanding
        steps.append(Step(
            "Company value", company_value,
            f"{m(sum_present_values)} (present values incl. terminal) + {m(inputs.cash)} (cash) - {m(inputs.long_term_debt)} (debt)",
            USD_MILLIONS,
        ))
        steps.append(Step("Value per share", value_per_share, f"{m(company_value)} / {m(inputs.shares_outstanding)} (USD m / shares m)"))

        # Step 6: exit-multiple alternative, shown for comparison only.
        exit_terminal_value = present_values[-1] * EXIT_MULTIPLE
        sum_projected_present_values = cents(sum(present_values))
        exit_company_value = cents(
            exit_terminal_value + sum_projected_present_values + inputs.cash - inputs.long_term_debt
        )
        steps.append(Step(
            "Company value, exit multiple", exit_company_value,
            f"{m(exit_terminal_value)} (year {last} present value x {EXIT_MULTIPLE}) + {m(sum_projected_present_values)}"
            f" (present values) + {m(inputs.cash)} (cash) - {m(inputs.long_term_debt)} (debt)", USD_MILLIONS,
        ))
        steps.append(Step(
            "Value per share, exit multiple", cents(exit_company_value / inputs.shares_outstanding),
            f"{m(exit_company_value)} / {m(inputs.shares_outstanding)} (USD m / shares m)",
        ))

        return ValuationResult(
            self.name, ticker, inputs.fiscal_period, price_date, current_price, value_per_share, tuple(steps)
        )


DISCOUNT_LABEL = "Discount rate"


def _discount_rate(ticker: str, day, params: Mapping[str, float | None],
                   capm: CapmLookup | None) -> tuple[float, list[Step]]:
    """The discount rate and the steps that show where it came from: given, CAPM as of `day`, or the
    default when CAPM has no prices."""
    if params["discount"] is not None:
        return params["discount"], [Step(DISCOUNT_LABEL, params["discount"], "given", PERCENT)]
    if capm is None:
        reason = "no market prices on this server"
    else:
        try:
            inputs = capm(ticker, day)
        except AnalysisError as exc:
            reason = str(exc)
        else:
            beta, premium = inputs.beta, params["premium"]
            rate, formula = market.cost_of_equity(inputs, premium)
            return rate, [
                Step("Risk-free rate", inputs.risk_free, f"10-year US Treasury yield on {inputs.day}", PERCENT),
                Step("Beta (adjusted)", beta.adjusted,
                     f"2/3 x {beta.raw} (raw: {beta.months} monthly returns vs {beta.market}, "
                     f"{beta.first} to {beta.last}) + 1/3"),
                Step("Equity risk premium", premium, "given" if premium != market.EQUITY_RISK_PREMIUM
                     else "Kroll's recommended US premium", PERCENT),
                Step(DISCOUNT_LABEL, rate, f"{formula}; CAPM cost of equity", PERCENT),
            ]
    return FALLBACK_DISCOUNT, [Step(DISCOUNT_LABEL, FALLBACK_DISCOUNT, f"{FALLBACK_DISCOUNT} (default): {reason}", PERCENT)]


def read_inputs(financials: pd.DataFrame, fiscal_period: str) -> DcfInputs:
    """Pick the model's five figures out of a company's statement rows.

    Only single-quarter and point-in-time rows (`qtrs == "0"`) are used. Cash, debt and shares come
    from rows dated on the requested period's end date; operating cash flow and capital expenditures
    are summed over the four quarters ending on that date.
    """
    year, quarter = split_fiscal_period(fiscal_period)
    single_quarter = financials[financials["qtrs"] == "0"]
    end = period_end(single_quarter, year, quarter)
    on_end_date = single_quarter[single_quarter["data_date"] == end]
    first_row = on_end_date.iloc[0]
    found_period = f"{first_row['fy']}{first_row['fq']}"

    cash_rows = _rows_named(on_end_date, "BS", [CASH])
    if cash_rows.empty:
        cash_rows = _rows_named(on_end_date, "CF", [CASH_END_OF_PERIOD])

    shares = _first_value(_rows_named(on_end_date, "BS", [SHARES_OUTSTANDING]), "shares outstanding", found_period)
    if shares == 0:
        raise AnalysisError(f"Shares outstanding is reported as 0 for {found_period}; no per-share value.")

    to_date = single_quarter[single_quarter["data_date"] <= end]
    operating_cash_flow, ocf_formula = _trailing_sum(to_date, OPERATING_CASH_FLOW, end, "operating cash flow", found_period)
    capital_expenditures, capex_formula = _trailing_sum(to_date, CAPITAL_EXPENDITURES, end, "capital expenditures", found_period)
    return DcfInputs(
        fiscal_period=found_period,
        period_end=end,
        cash=_first_value(cash_rows, "cash and cash equivalents", found_period),
        long_term_debt=_first_value(_rows_named(on_end_date, "BS", LONG_TERM_DEBT), "long-term debt", found_period),
        operating_cash_flow=operating_cash_flow,
        capital_expenditures=capital_expenditures,
        shares_outstanding=shares,
        ttm_formulas=(ocf_formula, capex_formula),
    )


def _trailing_sum(rows: pd.DataFrame, names: tuple[str, ...], end: str, description: str, fiscal_period: str) -> tuple[float, str]:
    """Sum of a cash flow line over the four quarters ending on `end`, and the sum written out.

    Per quarter the first matching row in table order counts. The four quarters must be
    consecutive: the oldest ends about nine months before `end`.
    """
    named = _rows_named(rows, "CF", names)
    by_quarter = named[named["value"].notna()].groupby("data_date", sort=True)["value"].first().iloc[-QUARTERS_PER_YEAR:]
    if len(by_quarter) < QUARTERS_PER_YEAR or by_quarter.index[-1] != end or _span_days(by_quarter.index) > MAX_YEAR_SPAN_DAYS:
        raise AnalysisError(
            f"No {description} reported for each of the four quarters to {fiscal_period}; the DCF model needs "
            "a full year (trailing twelve months)."
        )
    return cents(float(by_quarter.sum())), " + ".join(m(v) for v in by_quarter.tolist())


def _span_days(dates) -> int:
    return (parse_data_date(dates[-1]) - parse_data_date(dates[0])).days


def _rows_named(rows: pd.DataFrame, statement: str, names: list[str] | tuple[str, ...]) -> pd.DataFrame:
    """Rows whose display name is one of `names`, in table order.

    KNOWN-BUG(TAG-OR): only the first name must be on `statement`; the other names match rows on
    any statement. E.g. a "Long Term Debt" row on the cash flow statement counts as balance-sheet debt.
    """
    first_name, other_names = names[0], list(names[1:])
    first_name_on_statement = (rows["stmt"] == statement) & (rows["tag_renamed"] == first_name)
    other_name_anywhere = rows["tag_renamed"].isin(other_names)
    return rows[first_name_on_statement | other_name_anywhere]


def _first_value(rows: pd.DataFrame, description: str, fiscal_period: str) -> float:
    """Value of the first row, or an error naming the missing figure."""
    value = rows["value"].iloc[0] if len(rows) else None
    if value is None or pd.isna(value):
        raise AnalysisError(f"No {description} reported for {fiscal_period}; the DCF model needs it.")
    return float(value)

