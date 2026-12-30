"""Discounted cash flow (DCF) model.

The method, step by step (names match the code below):

  1. Free cash flow to the firm over the last year (trailing twelve months: the latest four reported
     quarters, each line summed over them). Operating cash flow is reported after interest paid, so
     after-tax interest is added back: the cash flow then belongs to lenders and shareholders alike,
     matching the WACC it is discounted at and the debt subtracted in step 5:
         fcf[0] = operating_cash_flow + interest_expense * (1 - tax_rate) - capital_expenditures
     tax_rate = income tax / income before taxes; the 21% US federal rate when that is missing,
     negative or above 50%. Interest not reported for each of the four quarters = none added back.

  2. Project it forward. Growth starts at `growth_rate` and shrinks by `growth_decline` each year.
     `growth_rate` left blank is analysts' expected EPS growth for the latest period
     (services/valuation/base.consensus_growth), else 9%:
         growth_in_year[y] = growth_rate * (1 - growth_decline) ** (y - 1)
         fcf[y]            = fcf[y - 1] * (1 + growth_in_year[y])          for y = 1 .. years

  3. Discount each projected year back to today:
         present_value[y] = fcf[y] / (1 + discount_rate) ** y
     `discount_rate` is the weighted average cost of capital (WACC). Left blank, it is computed as of the
     period end (services/market.py):
         cost_of_equity = risk_free + adjusted_beta * premium                      (CAPM)
         cost_of_debt   = interest_expense / debt
         discount_rate  = E/(D+E) * cost_of_equity + D/(D+E) * cost_of_debt * (1 - tax_rate)
     with the 10-year Treasury yield, beta over the five years before the period end, `premium`
     (default 5%, Kroll's recommended US equity risk premium), E = price x shares and D = debt (step 5).
     The cost of equity is 9% when there are not enough prices; the cost of debt is the risk-free rate
     + 1.5% when interest / debt is missing or outside 0-20% (the cost of equity when there is no
     risk-free rate either). A given `discount` is used as the WACC.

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
         company_value   = sum(present_value) + terminal_present_value + cash - debt
     (the cash flows are the whole firm's, so debt is subtracted once, here). Debt is all of it, short-
     and long-term: non-current long-term debt + its current portion + short-term borrowings and
     commercial paper (figures.total_debt, as on the ratios page).
         value_per_share = company_value / shares_outstanding

  6. Alternative ("exit multiple"): replace the terminal value with 12 x the last year's present value:
         exit_company_value = present_value[last] * 12 + sum(present_value) + cash - debt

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
from draupnir.models.valuation import PERCENT, SHARES_MILLIONS, USD_MILLIONS, Caution, Projection, Step, ValuationResult
from draupnir.services import market
from draupnir.services.figures import period_end, total_debt, trailing_capex
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup
from draupnir.services.valuation.base import (EQUITY_RISK_PREMIUM, DISCOUNT_LABEL, ValuationModel, consensus_growth, equity_cost,
                                             growth_step, past_eps_growth, millions as m, whole_years)
from draupnir.utils.helpers import cents, parse_data_date

EXIT_MULTIPLE = 12
FALLBACK_GROWTH = 0.09       # year-1 growth when none is given and analysts give none
STATUTORY_TAX_RATE = 0.21    # US federal corporate rate, when the filed rate is unusable
MAX_TAX_RATE = 0.5
DEBT_SPREAD = 0.015          # over the risk-free rate, when interest / debt gives no cost of debt
MAX_DEBT_RATE = 0.20
MAX_TERMINAL_SHARE = 0.80    # terminal value is typically 60-80% of a DCF's total (McKinsey, Valuation)
QUARTERS_PER_YEAR = 4
MAX_YEAR_SPAN_DAYS = 300   # first to last end date of four consecutive quarters is ~273 days

# --- Which statement lines feed the model -------------------------------------------------------
# Lines are matched by display name: our curated name from data/tag_map.csv when there is one,
# otherwise the SEC tag split into words. Where several names are listed, the first row found wins.

CASH = "Cash And Cash Equivalents"                                  # balance sheet
CASH_END_OF_PERIOD = "Cash And Cash Equivalents (End Of Period)"    # cash flow statement, used if the above is missing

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

INTEREST_EXPENSE = ("Interest Expense", "Interest Expense (Nonoperating)", "Interest Expense (Operating)")  # IS
INCOME_TAX = ("Income Tax Expense",)                                 # income statement
INCOME_BEFORE_TAXES = ("Income Before Taxes",)                       # income statement


@dataclass(frozen=True)
class DcfInputs:
    """The five figures the model takes from the company's statements, plus where they came from."""

    fiscal_period: str          # e.g. "2010Q3"
    period_end: str             # YYYYMMDD; the price is taken on this date
    cash: float
    debt: float                 # short- and long-term (figures.total_debt)
    operating_cash_flow: float  # trailing twelve months
    capital_expenditures: float # trailing twelve months
    shares_outstanding: float
    ttm_formulas: tuple[str, str] = ("", "")   # how the two sums were formed, for the step table
    interest_expense: tuple[float, str] | None = None     # trailing twelve months and its sum; None = not reported
    income_tax: tuple[float, str] | None = None
    income_before_taxes: tuple[float, str] | None = None


class DcfModel(ValuationModel):
    name = "dcf"
    label = "Discounted Cash Flow"
    blank = {"growth": "analysts' consensus", "discount": "CAPM"}

    def default_params(self) -> dict[str, float | None]:
        return {
            "years": 5,               # projection horizon
            "growth": None,           # free cash flow growth in year 1; None = analysts' consensus, else 9%
            "decline": 0.05,          # each later year's growth is this fraction lower than the year before
            "discount": None,         # required annual return; None = CAPM cost of equity, else 9%
            "premium": EQUITY_RISK_PREMIUM,  # equity risk premium for CAPM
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
        sic: int | None = None,
    ) -> ValuationResult:
        years = whole_years(params, "years")
        growth_decline = params["decline"]
        terminal_growth = params["terminal_growth"]
        fade = whole_years(params, "fade")
        if years < 1:
            raise AnalysisError("Project at least one year.")
        if fade < 0:
            raise AnalysisError("Fade years cannot be negative.")

        inputs = read_inputs(financials, fiscal_period)
        price_date = parse_data_date(inputs.period_end)
        current_price = cents(price(ticker, price_date))
        interest = inputs.interest_expense[0] if inputs.interest_expense else 0.0
        tax_rate, tax_step, tax_warning = _tax_rate(inputs)
        warnings = [tax_warning] if tax_warning and (interest > 0 or inputs.debt > 0) else []
        if inputs.interest_expense is None and inputs.debt > 0:
            warnings.append(Caution(
                "Interest expense not reported",
                f"Interest expense is not reported for each of the four quarters to {inputs.fiscal_period}, "
                f"though the company has {m(inputs.debt)} million USD of debt: none is "
                "added back, so the free cash flow is understated."))
        if params["discount"] is not None:
            discount_rate = params["discount"]
            discount_steps = [Step(DISCOUNT_LABEL, discount_rate, "given (used as the WACC)", PERCENT, "discount")]
        else:
            discount_rate, discount_steps, wacc_warnings = _wacc(ticker, price_date, params, capm, inputs, current_price,
                                                                 interest, tax_rate)
            warnings += wacc_warnings
        if discount_rate <= terminal_growth:
            raise AnalysisError(f"The discount rate ({discount_rate}) must exceed the terminal growth rate "
                                f"({terminal_growth}).")
        growth_rate, how, growth_assumed = params["growth"], "given", False
        if growth_rate is None:
            growth_rate, how = consensus_growth(ticker, financials, inputs.period_end, consensus)
            if growth_rate is None:
                growth_rate, how, growth_assumed = FALLBACK_GROWTH, f"{FALLBACK_GROWTH} (default): {how}", True
        steps = [
            Step("Cash and cash equivalents", inputs.cash, unit=USD_MILLIONS),
            Step("Debt (short- and long-term)", inputs.debt, unit=USD_MILLIONS),
            Step("Operating cash flow, last 12 months", inputs.operating_cash_flow, inputs.ttm_formulas[0], USD_MILLIONS),
            Step("Capital expenditures, last 12 months", inputs.capital_expenditures, inputs.ttm_formulas[1], USD_MILLIONS),
            Step("Shares outstanding", inputs.shares_outstanding, unit=SHARES_MILLIONS),
            Step("Interest expense, last 12 months", interest,
                 inputs.interest_expense[1] if inputs.interest_expense
                 else "not reported for each of the four quarters: none added back", USD_MILLIONS),
            tax_step,
            growth_step(growth_rate, how, growth_assumed),
            *discount_steps,
            Step("Years projected", years, key="years"),
            Step("Decline of growth a year", growth_decline, unit=PERCENT, key="decline"),
            Step("Terminal growth", terminal_growth, unit=PERCENT, key="terminal_growth"),
        ]
        if fade:
            steps.append(Step("Years sliding to terminal growth", fade, key="fade"))

        # Step 1: trailing-twelve-month free cash flow to the firm (after-tax interest added back).
        after_tax_interest = cents(interest * (1 - tax_rate))
        fcf = cents(inputs.operating_cash_flow + after_tax_interest - inputs.capital_expenditures)
        steps.append(Step("Year 0 free cash flow", fcf,
                          f"{m(inputs.operating_cash_flow)} + {m(interest)} x (1 - {tax_rate}) (after-tax interest) "
                          f"- {m(inputs.capital_expenditures)}", USD_MILLIONS, "free_cash_flow"))
        if fcf <= 0:
            warnings.append(Caution(
                f"Free cash flow is {'negative' if fcf < 0 else 'zero'}",
                f"Free cash flow over the last 12 months is {'negative' if fcf < 0 else 'zero'} "
                f"({m(fcf)} million USD): growing it forward cannot give a meaningful value. A DCF does "
                "not fit a company spending more than it brings in (heavy build-outs, early growth)."))

        # Steps 2 and 3: grow, then discount, each projected year.
        present_values, starting_fcf = [], fcf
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
        # No share when the present values sum to zero (zero free cash flow throughout; warned above).
        terminal_share = terminal_present_value / sum_present_values if sum_present_values else None
        if fcf > 0 and terminal_share is not None and terminal_share > MAX_TERMINAL_SHARE:
            warnings.append(Caution(
                f"{terminal_share:.0%} of the present values lie beyond year {last}",
                f"The terminal value is {terminal_share:.1%} of the present values "
                f"(typically 60-80%): the result rests mostly on growth after year {last}. With the discount rate "
                f"({discount_rate:.2%}) only {(discount_rate - terminal_growth) * 100:.2f} points above terminal growth "
                f"({terminal_growth:.2%}), small changes in either move it a lot. Compare the exit-multiple value, "
                "or let growth slide down gradually with fade."))
        company_value = cents(sum_present_values + inputs.cash - inputs.debt)
        value_per_share = company_value / inputs.shares_outstanding
        steps.append(Step(
            "Company value", company_value,
            f"{m(sum_present_values)} (present values incl. terminal) + {m(inputs.cash)} (cash) - {m(inputs.debt)} (debt)",
            USD_MILLIONS,
        ))
        steps.append(Step("Value per share", value_per_share, f"{m(company_value)} / {m(inputs.shares_outstanding)} (USD m / shares m)"))

        # Step 6: exit-multiple alternative, shown for comparison only.
        exit_terminal_value = present_values[-1] * EXIT_MULTIPLE
        sum_projected_present_values = cents(sum(present_values))
        exit_company_value = cents(
            exit_terminal_value + sum_projected_present_values + inputs.cash - inputs.debt
        )
        steps.append(Step(
            "Company value, exit multiple", exit_company_value,
            f"{m(exit_terminal_value)} (year {last} present value x {EXIT_MULTIPLE}) + {m(sum_projected_present_values)}"
            f" (present values) + {m(inputs.cash)} (cash) - {m(inputs.debt)} (debt)", USD_MILLIONS,
        ))
        steps.append(Step(
            "Value per share, exit multiple", cents(exit_company_value / inputs.shares_outstanding),
            f"{m(exit_company_value)} / {m(inputs.shares_outstanding)} (USD m / shares m)",
        ))

        # What a price assumes: steady growth over the projected years in place of steps 2 and 3b, all else the same.
        projection = None if starting_fcf <= 0 else Projection(
            "free cash flow", starting_fcf / inputs.shares_outstanding,
            f"${starting_fcf / inputs.shares_outstanding:,.2f} a share over the last 12 months", last, last, discount_rate, 1.0,
            (1 + terminal_growth) / (discount_rate - terminal_growth), f"{terminal_growth * 100:g}% a year forever",
            extra=(inputs.cash - inputs.debt) / inputs.shares_outstanding,
            past_eps_growth=past_eps_growth(financials, inputs.period_end))
        return ValuationResult(
            self.name, ticker, inputs.fiscal_period, price_date, current_price, value_per_share, tuple(steps),
            tuple(warnings), projection=projection,
        )


def _tax_rate(inputs: DcfInputs) -> tuple[float, Step, Caution | None]:
    """Income tax / income before taxes over the last 12 months, else the US federal rate and a warning."""
    if inputs.income_tax is None or inputs.income_before_taxes is None:
        reason = "income tax or income before taxes not reported"
    else:
        (tax, tax_sum), (pretax, pretax_sum) = inputs.income_tax, inputs.income_before_taxes
        rate = round(tax / pretax, 4) if pretax > 0 else None
        if rate is not None and 0 <= rate <= MAX_TAX_RATE:
            return rate, Step(TAX_LABEL, rate, f"{m(tax)} (income tax) / {m(pretax)} (income before taxes)", PERCENT), None
        reason = f"filed rate {m(tax)} / {m(pretax)} is not between 0% and {MAX_TAX_RATE:.0%}"
    return (STATUTORY_TAX_RATE, Step(TAX_LABEL, STATUTORY_TAX_RATE, f"{STATUTORY_TAX_RATE} (US federal rate): {reason}", PERCENT),
            Caution(f"Tax rate assumed at {STATUTORY_TAX_RATE:.0%}",
                    f"Tax rate assumed at the {STATUTORY_TAX_RATE:.0%} US federal rate: {reason}."))


TAX_LABEL = "Tax rate"


def _wacc(ticker: str, day, params: Mapping[str, float | None], capm: CapmLookup | None, inputs: DcfInputs,
          price: float, interest: float, tax_rate: float) -> tuple[float, list[Step], list[Caution]]:
    """The weighted average cost of capital as of `day`, the steps that show it and warnings."""
    equity_rate, steps, capm_inputs, warning = equity_cost(ticker, day, params["premium"], capm, "Cost of equity")
    warnings = [warning] if warning else []
    debt = inputs.debt
    equity = cents(price * inputs.shares_outstanding)
    steps.append(Step("Equity at market value", equity, f"{price} (price) x {m(inputs.shares_outstanding)} (shares)", USD_MILLIONS))
    if debt <= 0:
        steps.append(Step(DISCOUNT_LABEL, equity_rate, "no debt: WACC = cost of equity", PERCENT, "discount", fallback=warning is not None))
        return equity_rate, steps, warnings
    measured = round(interest / debt, 4)
    if 0 < measured <= MAX_DEBT_RATE:
        debt_rate, how = measured, f"{m(interest)} (interest) / {m(debt)} (debt)"
    else:
        reason = ("interest expense not reported for each of the four quarters" if inputs.interest_expense is None
                  else f"interest / debt = {m(interest)} / {m(debt)} is not between 0% and {MAX_DEBT_RATE:.0%}")
        if capm_inputs is not None:
            debt_rate = round(capm_inputs.risk_free + DEBT_SPREAD, 4)
            how = f"{capm_inputs.risk_free} (risk-free) + {DEBT_SPREAD} (spread): {reason}"
        else:
            debt_rate, how = equity_rate, f"the cost of equity: {reason}, and no risk-free rate"
        warnings.append(Caution(
            f"Cost of debt assumed at {debt_rate:.2%}",
            f"Cost of debt assumed at {debt_rate:.2%}, not measured: {reason}."))
    steps.append(Step("Cost of debt", debt_rate, how, PERCENT))
    rate, formula = market.wacc(equity, debt, equity_rate, debt_rate, tax_rate)
    steps.append(Step(DISCOUNT_LABEL, rate, f"WACC: {formula}", PERCENT, "discount"))
    return rate, steps, warnings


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
    capex, main_part_filed = trailing_capex(to_date, end)
    if capex is not None:
        capital_expenditures, capex_formula = cents(sum(capex)), " + ".join(m(v) for v in capex)
    else:       # the wider list (KNOWN-BUG CAPEX-TAGS), but not against a filed main part it would leave out
        capital_expenditures, capex_formula = _trailing_sum(to_date.iloc[:0] if main_part_filed else to_date,
                                                            CAPITAL_EXPENDITURES, end, "capital expenditures", found_period)
    interest = _trailing(to_date, "IS", INTEREST_EXPENSE, end)
    return DcfInputs(
        fiscal_period=found_period,
        period_end=end,
        cash=_first_value(cash_rows, "cash and cash equivalents", found_period),
        debt=_debt(on_end_date, found_period),
        operating_cash_flow=operating_cash_flow,
        capital_expenditures=capital_expenditures,
        shares_outstanding=shares,
        ttm_formulas=(ocf_formula, capex_formula),
        interest_expense=interest if interest is None or interest[0] > 0 else None,
        income_tax=_trailing(to_date, "IS", INCOME_TAX, end),
        income_before_taxes=_trailing(to_date, "IS", INCOME_BEFORE_TAXES, end),
    )


def _trailing_sum(rows: pd.DataFrame, names: tuple[str, ...], end: str, description: str, fiscal_period: str) -> tuple[float, str]:
    """Sum of a cash flow line over the four quarters ending on `end`, and the sum written out.

    Per quarter the first matching row in table order counts. The four quarters must be
    consecutive: the oldest ends about nine months before `end`.
    """
    found = _trailing(rows, "CF", names, end)
    if found is None:
        raise AnalysisError(
            f"No {description} reported for each of the four quarters to {fiscal_period}; the DCF model needs "
            "a full year (trailing twelve months). The company may file it under a line Draupnir does not read, or not "
            "for every quarter, so asking again before its next filing will not help."
        )
    return found


def _trailing(rows: pd.DataFrame, statement: str, names: tuple[str, ...], end: str) -> tuple[float, str] | None:
    """`_trailing_sum` on `statement`, or None when the four quarters are not all reported."""
    named = _rows_named(rows, statement, names)
    by_quarter = named[named["value"].notna()].groupby("data_date", sort=True)["value"].first().iloc[-QUARTERS_PER_YEAR:]
    if len(by_quarter) < QUARTERS_PER_YEAR or by_quarter.index[-1] != end or _span_days(by_quarter.index) > MAX_YEAR_SPAN_DAYS:
        return None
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


def _debt(on_end_date: pd.DataFrame, fiscal_period: str) -> float:
    """All debt on the balance sheet dated on the period end, short- and long-term."""
    balance_sheet = on_end_date[(on_end_date["stmt"] == "BS") & on_end_date["value"].notna()]

    def value(names: tuple[str, ...]) -> float | None:
        for name in names:
            values = balance_sheet.loc[balance_sheet["tag_renamed"] == name, "value"]
            if len(values):
                return float(values.iloc[0])
        return None

    no_debt_line = []
    debt = total_debt(value, no_debt_line)
    if no_debt_line:
        raise AnalysisError(f"No debt reported for {fiscal_period}; the DCF model needs it.")
    return debt


def _first_value(rows: pd.DataFrame, description: str, fiscal_period: str) -> float:
    """Value of the first row, or an error naming the missing figure."""
    value = rows["value"].iloc[0] if len(rows) else None
    if value is None or pd.isna(value):
        raise AnalysisError(f"No {description} reported for {fiscal_period}; the DCF model needs it.")
    return float(value)

