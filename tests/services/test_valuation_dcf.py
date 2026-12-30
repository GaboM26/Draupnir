from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Beta, CapmInputs
from draupnir.services.returns import growth_needed
from draupnir.services.valuation import MODELS


def _row(stmt, name, value, data_date="20100630", fy="2010", fq="Q2", qtrs="0"):
    return {"stmt": stmt, "tag_renamed": name, "value": value, "data_date": data_date, "fy": fy, "fq": fq, "qtrs": qtrs}


FINANCIALS = pd.DataFrame([
    _row("BS", "Cash And Cash Equivalents", 50.0),
    _row("BS", "Long-Term Debt (Non-current)", 30.0),
    _row("CF", "Cash From Operating Activities", 40.0),
    _row("CF", "Capital Expenditures", 5.0),
    _row("BS", "Shares Outstanding", 10.0),
    _row("CF", "Cash From Operating Activities", 999.0, qtrs="2"),   # cumulative: ignored
    # the three quarters before: trailing twelve months = 100 operating cash flow, 20 capex
    _row("CF", "Cash From Operating Activities", 20.0, "20100331", fq="Q1"),
    _row("CF", "Capital Expenditures", 5.0, "20100331", fq="Q1"),
    _row("CF", "Cash From Operating Activities", 25.0, "20091231", fy="2009", fq="Q4"),
    _row("CF", "Capital Expenditures", 5.0, "20091231", fy="2009", fq="Q4"),
    _row("CF", "Cash From Operating Activities", 15.0, "20090930", fy="2009", fq="Q3"),
    _row("CF", "Capital Expenditures", 5.0, "20090930", fy="2009", fq="Q3"),
    _row("CF", "Cash From Operating Activities", 500.0, "20090630", fy="2009", fq="Q2"),  # older than a year
])
PARAMS = {"years": 2, "growth": 0.1, "decline": 0.5, "discount": 0.1, "terminal_growth": 0.0, "fade": 0}


def test_worked_example():
    prices = []
    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: prices.append((t, d)) or 50.0, PARAMS)
    steps = {s.label: s.value for s in result.steps}
    # trailing twelve months: OCF 15 + 25 + 20 + 40 = 100, capex 4 x 5 = 20
    assert steps["Operating cash flow, last 12 months"] == 100.0
    assert steps["Capital expenditures, last 12 months"] == 20.0
    # FCF 80 -> 88.0 (x1.1) -> 92.4 (x1.05); PVs 80.0, 76.36
    assert steps["Year 0 free cash flow"] == 80.0
    assert steps["Year 2 free cash flow"] == 92.4
    assert steps["Year 2 present value"] == 76.36
    # terminal 924.0 discounted over both projected years: 924 / 1.21
    assert steps["Terminal present value"] == 763.64
    assert steps["Company value"] == 940.0  # 80.0 + 76.36 + 763.64 + 50 - 30
    assert result.intrinsic_value == pytest.approx(94.0)
    assert steps["Value per share, exit multiple"] == 109.27  # (916.32 + 156.36 + 20) / 10
    assert prices == [("abc", pd.Timestamp("2010-06-30").date())]
    assert result.fiscal_period == "2010Q2"
    assert result.verdict == "Undervalued by 88.00%."


@pytest.mark.parametrize("name", ["Payments To Acquire Other Productive Assets",                  # Verizon
                                  "Payments To Acquire Other Property Plant And Equipment"])     # Eli Lilly
def test_capital_expenditures_filed_under_another_name(name):
    rows = FINANCIALS.replace("Capital Expenditures", name)
    result = MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 50.0, PARAMS)
    assert {s.label: s.value for s in result.steps}["Capital expenditures, last 12 months"] == 20.0


def _capex_as(parts):
    """FINANCIALS with the capital expenditures filed as `parts`: {line: its value in each quarter, None = not filed}."""
    dates = [("20090930", "2009", "Q3"), ("20091231", "2009", "Q4"), ("20100331", "2010", "Q1"), ("20100630", "2010", "Q2")]
    rows = [_row("CF", name, v, *when) for name, values in parts.items() for v, when in zip(values, dates) if v is not None]
    return pd.concat([FINANCIALS[FINANCIALS["tag_renamed"] != "Capital Expenditures"], pd.DataFrame(rows)], ignore_index=True)


OTHER, DRILLING = "Payments To Acquire Other Property Plant And Equipment", "Payments To Explore And Develop Oil And Gas Properties"


@pytest.mark.parametrize("parts, expected", [
    ({DRILLING: [4.0] * 4, OTHER: [1.0] * 4}, 20.0),                                        # Antero: not 4.0
    ({DRILLING: [5.0] * 4, OTHER: [0.01, None, None, None]}, 20.01),                        # Northern Oil: too small to matter
    ({"Payments For Flight Equipment": [4.0] * 4, OTHER: [1.0] * 4,
      "Payments To Acquire Productive Assets": [5.0, None, None, None]}, 20.0),            # Delta: the total stopped
    ({DRILLING: [5.0] * 4, "Payments To Acquire Oil And Gas Property And Equipment": [3.0] * 4}, 20.0),   # GRNT: acquisitions
    ({"Payments For Flight Equipment": [4.0] * 4, "Capital Expenditures": [1.0] * 4}, 20.0),              # SkyWest: ground only
    ({"Payments For Flight Equipment": [4.0] * 4, "Capital Expenditures": [5.0] * 4}, 20.0),              # the whole, and a part
    ({OTHER: [5.0] * 4, "Payments To Develop Real Estate Assets": [0.0] * 4}, 20.0),
])
def test_capital_expenditures_filed_in_parts_are_added_up(parts, expected):
    result = MODELS["dcf"].calculate("abc", "2010Q2", _capex_as(parts), lambda t, d: 50.0, PARAMS)
    assert {s.label: s.value for s in result.steps}["Capital expenditures, last 12 months"] == expected


@pytest.mark.parametrize("parts", [
    {DRILLING: [4.0, 4.0, 4.0, None], OTHER: [1.0] * 4},                                    # a main part is missing
    {OTHER: [1.0] * 4, "Payments To Develop Real Estate Assets": [4.0] * 4},                # the main spending is elsewhere
    {DRILLING: [4.0] * 4, OTHER: [None, None, 3.0, 0.1],
     "Capital Expenditures Incurred But Not Yet Paid": [1.0] * 4},                           # Magnolia: not the unpaid bills
    {OTHER: [1.0] * 4, "Capital Expenditures": [5.0, None, 5.0, 5.0]},                      # Alliant: "other" is not the whole
    {DRILLING: [4.0] * 4, "Payments To Acquire Productive Assets": [6.0, 6.0, None, None]},  # Matador: pipelines missing
])
def test_capital_expenditures_with_a_part_missing_are_refused(parts):
    with pytest.raises(AnalysisError, match="No capital expenditures"):
        MODELS["dcf"].calculate("abc", "2010Q2", _capex_as(parts), lambda t, d: 50.0, PARAMS)


def test_needs_four_consecutive_quarters_of_cash_flow():
    missing_q4 = FINANCIALS[FINANCIALS["fq"] != "Q4"]
    with pytest.raises(AnalysisError, match="each of the four quarters"):
        MODELS["dcf"].calculate("abc", "2010Q2", missing_q4, lambda t, d: 1.0, PARAMS)


def test_debt_includes_current_maturities_and_short_term_borrowings():
    rows = pd.concat([FINANCIALS, pd.DataFrame([_row("BS", "Long-Term Debt (Current)", 4.0),
                                                _row("BS", "Short-Term Borrowings", 6.0),
                                                _row("IS", "Long Term Debt", 5.0)])])     # not a balance-sheet line
    steps = {s.label: s.value for s in MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 1.0, PARAMS).steps}
    assert steps["Debt (short- and long-term)"] == 40.0                                   # 30 + 4 + 6
    assert steps["Company value"] == 930.0                                                # worked example 940 - 10
    only_short_term = pd.concat([FINANCIALS.drop(index=1), pd.DataFrame([_row("BS", "Short-Term Borrowings", 6.0)])])
    steps = {s.label: s.value for s in MODELS["dcf"].calculate("abc", "2010Q2", only_short_term, lambda t, d: 1.0, PARAMS).steps}
    assert steps["Debt (short- and long-term)"] == 6.0
    finance_leases = pd.concat([FINANCIALS.drop(index=1),
                                pd.DataFrame([_row("BS", "Long Term Debt And Finance Leases (Non-current)", 30.0)])])
    steps = {s.label: s.value for s in MODELS["dcf"].calculate("abc", "2010Q2", finance_leases, lambda t, d: 1.0, PARAMS).steps}
    assert steps["Debt (short- and long-term)"] == 30.0
    with pytest.raises(AnalysisError, match="No debt reported"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS.drop(index=1), lambda t, d: 1.0, PARAMS)


def test_missing_line_item_and_period():
    with pytest.raises(AnalysisError, match="shares outstanding"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS[FINANCIALS["tag_renamed"] != "Shares Outstanding"], lambda t, d: 1.0, PARAMS)
    zero_shares = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["tag_renamed"] != "Shares Outstanding", 0.0))
    with pytest.raises(AnalysisError, match="reported as 0"):
        MODELS["dcf"].calculate("abc", "2010Q2", zero_shares, lambda t, d: 1.0, PARAMS)
    with pytest.raises(AnalysisError, match="2010Q3"):
        MODELS["dcf"].calculate("abc", "2010Q3", FINANCIALS, lambda t, d: 1.0, PARAMS)
    with pytest.raises(AnalysisError, match="discount rate"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 1.0, {**PARAMS, "terminal_growth": 0.1})


def test_growth_defaults_to_analysts_consensus_else_nine_percent():
    from draupnir.models.valuation import EpsConsensus

    params = {**PARAMS, "growth": None}
    consensus = lambda ticker: EpsConsensus(last_year_eps=4.0, next_year_eps=4.84, analysts=12)
    steps = {s.label: s for s in MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 1.0, params, consensus).steps}
    assert not steps["Growth rate"].fallback
    assert steps["Growth rate"].value == 0.1 and "12 analysts" in steps["Growth rate"].formula
    assert steps["Year 1 free cash flow"].value == 88.0                     # 80 * 1.1, as in the worked example
    steps = {s.label: s for s in MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 1.0, params).steps}
    assert steps["Growth rate"].value == 0.09 and steps["Growth rate"].fallback and "default" in steps["Growth rate"].formula
    assert MODELS["dcf"].default_params()["growth"] is None


def test_fade_slides_growth_to_the_terminal_rate():
    no_fade = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, PARAMS)   # fade 0: the worked example
    assert not any(s.label.startswith("Post year") for s in no_fade.steps)
    inputs = [s.key for s in no_fade.steps if s.key]
    assert inputs == ["growth", "discount", "years", "decline", "terminal_growth", "free_cash_flow"]

    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "fade": 1})
    steps = {s.label: s for s in result.steps}
    assert [s.key for s in result.steps if s.key] == [*inputs[:-1], "fade", "free_cash_flow"]
    # year 2 grew 5%; year 3 halfway to the terminal 0%: 92.4 x 1.025 = 94.71, / 1.1^3 = 71.16
    assert steps["Post year 2 present value"].value == 71.16
    assert "years 3-3: growth 2.50%" in steps["Post year 2 present value"].formula
    # terminal from year 3: 947.1 / 1.1^3 = 711.57
    assert steps["Terminal present value"].value == 711.57
    assert steps["Company value"].value == 959.09   # 80.0 + 76.36 + 71.16 + 711.57 + 50 - 30
    assert steps["Value per share, exit multiple"].value == 110.14  # (71.16 x 12 + 227.52 + 20) / 10
    with pytest.raises(AnalysisError, match="Fade years cannot be negative"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "fade": -1})


def test_growth_needed_is_the_steady_growth_that_gives_the_price():
    params = {**PARAMS, "decline": 0.0}                    # 10% both years
    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, params)
    # per share: 8 grows, 2 of cash less debt; 8 + 8 + 88 / 1.1 (terminal 9.68 x 10 / 1.21) + 2 = 98
    assert result.intrinsic_value == pytest.approx(98.0)
    assert growth_needed(98.0, result.projection) == 0.1
    for fade in (0, 2):
        p = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "fade": fade}).projection
        assert p.years == 2 + fade
    needed = growth_needed(50.0, result.projection)
    assert MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0,
                                   {**params, "growth": needed}).intrinsic_value == pytest.approx(50.0, abs=0.05)


def test_no_growth_makes_a_negative_cash_flow_worth_a_price():
    rows = FINANCIALS.copy()
    rows.loc[rows["tag_renamed"] == "Capital Expenditures", "value"] = 50.0
    assert MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 50.0, PARAMS).projection is None


@pytest.mark.parametrize("given, message", [
    ({"fade": "1.9"}, "fade must be a whole number"),
    ({"years": "2.5"}, "years must be a whole number"),
    ({"fade": "nan"}, "fade must be a finite number"),
    ({"years": "inf"}, "years must be a finite number"),
    ({"discount": "nan"}, "discount must be a finite number"),
])
def test_fractional_or_non_finite_params_are_refused(given, message):
    model = MODELS["dcf"]
    with pytest.raises(AnalysisError, match=message):
        model.calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, model.parse_params(given))



CAPM = CapmInputs(Beta(1.3, 1.2, 60, date(2005, 7, 31), date(2010, 6, 30), "SPY"), 0.04, date(2010, 6, 30))
QUARTER_ENDS = (("20100630", "2010", "Q2"), ("20100331", "2010", "Q1"), ("20091231", "2009", "Q4"), ("20090930", "2009", "Q3"))
WITH_INTEREST_AND_TAX = pd.concat([FINANCIALS, pd.DataFrame(
    [_row("IS", name, value, d, fy, fq) for d, fy, fq in QUARTER_ENDS
     for name, value in (("Interest Expense", 1.0), ("Income Tax Expense", 5.0), ("Income Before Taxes", 25.0))])])
BLANK_DISCOUNT = {**PARAMS, "discount": None, "premium": 0.05}


def test_wacc_worked_example():
    days = []
    result = MODELS["dcf"].calculate("abc", "2010Q2", WITH_INTEREST_AND_TAX, lambda t, d: 50.0, BLANK_DISCOUNT,
                                     capm=lambda t, day: days.append((t, day)) or CAPM)
    steps = {s.label: s for s in result.steps}
    assert days == [("abc", date(2010, 6, 30))]                     # as of the period end
    assert steps["Interest expense, last 12 months"].value == 4.0   # 1 x 4 quarters
    assert steps["Tax rate"].value == 0.2                           # 20 / 100
    assert steps["Cost of equity"].value == 0.1                     # 0.04 + 1.2 x 0.05
    assert steps["Equity at market value"].value == 500.0           # 50 x 10 shares
    assert steps["Cost of debt"].value == 0.1333                    # 4 / 30
    # 500 / 530 = 0.9434, 30 / 530 = 0.0566: 0.9434 x 0.1 + 0.0566 x 0.1333 x 0.8 = 0.1004
    assert steps["Discount rate"].value == 0.1004
    assert (steps["Discount rate"].key, steps["Equity risk premium"].key, steps["Cost of equity"].key) == ("discount", "premium", "")
    assert steps["Discount rate"].formula.startswith("WACC: 0.9434 (equity weight) x 0.1 + 0.0566 (debt weight)")
    assert steps["Year 0 free cash flow"].value == 83.2             # 100 + 4 x (1 - 0.2) - 20


def test_no_interest_or_tax_lines_fall_back():
    # no interest line: none added back; no tax lines: 21%; cost of debt = risk-free + 1.5%
    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, BLANK_DISCOUNT, capm=lambda t, day: CAPM)
    steps = {s.label: s for s in result.steps}
    assert steps["Year 0 free cash flow"].value == 80.0
    assert steps["Tax rate"].value == 0.21 and "US federal rate" in steps["Tax rate"].formula
    assert steps["Cost of debt"].value == 0.055 and "(spread)" in steps["Cost of debt"].formula
    assert steps["Discount rate"].value == 0.0968    # 0.9434 x 0.1 + 0.0566 x 0.055 x 0.79


def test_no_debt_is_the_cost_of_equity():
    rows = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["tag_renamed"] != "Long-Term Debt (Non-current)", 0.0))
    result = MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 50.0, BLANK_DISCOUNT, capm=lambda t, day: CAPM)
    step = next(s for s in result.steps if s.label == "Discount rate")
    assert step.value == 0.1 and step.formula == "no debt: WACC = cost of equity"


def test_cost_of_equity_falls_back_to_nine_percent_without_prices():
    def no_prices(ticker, day):
        raise AnalysisError("ABC has 20 months of prices; beta needs at least 36.")
    for capm in (None, no_prices):
        result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, BLANK_DISCOUNT, capm=capm)
        steps = {s.label: s for s in result.steps}
        assert steps["Cost of equity"].value == 0.09 and steps["Cost of equity"].formula.startswith("0.09 (default)")
        assert steps["Cost of debt"].value == 0.09                  # no risk-free rate either
    assert "beta needs at least 36" in steps["Cost of equity"].formula


def test_given_discount_is_the_wacc():
    result = MODELS["dcf"].calculate("abc", "2010Q2", WITH_INTEREST_AND_TAX, lambda t, d: 50.0, PARAMS,
                                     capm=lambda t, day: pytest.fail("not asked"))
    steps = {s.label: s for s in result.steps}
    assert steps["Discount rate"].formula == "given (used as the WACC)"
    assert steps["Year 0 free cash flow"].value == 83.2              # still the firm's cash flow


def test_discount_must_exceed_terminal_growth():
    with pytest.raises(AnalysisError, match=r"discount rate \(0.1004\) must exceed the terminal growth rate \(0.11\)"):
        MODELS["dcf"].calculate("abc", "2010Q2", WITH_INTEREST_AND_TAX, lambda t, d: 50.0,
                                {**BLANK_DISCOUNT, "terminal_growth": 0.11}, capm=lambda t, day: CAPM)


def _warnings(financials, params, capm=None):
    return MODELS["dcf"].calculate("abc", "2010Q2", financials, lambda t, d: 50.0, params, capm=capm).warnings


def test_warnings_say_what_was_assumed():
    found = _warnings(FINANCIALS, BLANK_DISCOUNT, lambda t, day: CAPM)    # debt 30, no interest or tax lines
    assert any(w.text.startswith("Interest expense is not reported for each of the four quarters to 2010Q2") for w in found)
    assert any(w.text.startswith("Tax rate assumed at the 21% US federal rate") for w in found)
    assert any(w.text.startswith("Cost of debt assumed at 5.50%") for w in found)
    assert not any("Cost of equity" in w.text for w in found)
    assert any(w.text.startswith("Cost of equity assumed at 9%") for w in _warnings(FINANCIALS, BLANK_DISCOUNT))
    # measured inputs: nothing assumed
    measured = _warnings(WITH_INTEREST_AND_TAX, BLANK_DISCOUNT, lambda t, day: CAPM)
    assert not any("assumed" in w.text or "not reported" in w.text for w in measured)


def test_tax_rate_warning_only_when_it_matters():
    no_debt = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["tag_renamed"] != "Long-Term Debt (Non-current)", 0.0))
    assert not any("Tax rate" in w.text for w in _warnings(no_debt, BLANK_DISCOUNT, lambda t, day: CAPM))


def test_warning_when_the_terminal_value_dominates():
    # worked example: terminal 763.64 of 920.0 present values = 83%, discount 10 points above 0% terminal growth
    found = _warnings(FINANCIALS, PARAMS)
    assert any(w.text.startswith("The terminal value is 83.0% of the present values (typically 60-80%)") and
               "only 10.00 points above terminal growth" in w.text for w in found)
    assert not any("terminal value" in w.text for w in _warnings(FINANCIALS, {**PARAMS, "years": 10}))   # 69%


def test_warning_when_free_cash_flow_is_negative():
    rows = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["tag_renamed"] != "Capital Expenditures", 50.0))
    found = _warnings(rows, PARAMS)                  # 100 - 200 = -100
    assert any(w.text.startswith("Free cash flow over the last 12 months is negative") for w in found)   # -100 USD
    assert not any("terminal value is" in w.text for w in found)


def test_terminal_share_just_above_the_threshold_warns():
    # no growth: terminal share = 1 / 1.116^2 = 80.29%, which rounds to 0.80 but is above 80%
    found = _warnings(FINANCIALS, {**PARAMS, "growth": 0.0, "discount": 0.116})
    assert any(w.text.startswith("The terminal value is 80.3% of the present values") for w in found)


def test_zero_free_cash_flow_is_a_warning_not_a_crash():
    rows = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["tag_renamed"] != "Capital Expenditures", 25.0))
    result = MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 50.0, PARAMS)   # 100 - 4 x 25 = 0
    assert any(w.text.startswith("Free cash flow over the last 12 months is zero") for w in result.warnings)
    assert not any("terminal value is" in w.text for w in result.warnings)
    assert result.intrinsic_value == pytest.approx(2.0)                                   # (0 + 50 cash - 30 debt) / 10
