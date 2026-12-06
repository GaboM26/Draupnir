from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Beta, CapmInputs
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


def test_needs_four_consecutive_quarters_of_cash_flow():
    missing_q4 = FINANCIALS[FINANCIALS["fq"] != "Q4"]
    with pytest.raises(AnalysisError, match="each of the four quarters"):
        MODELS["dcf"].calculate("abc", "2010Q2", missing_q4, lambda t, d: 1.0, PARAMS)


def test_or_list_ignores_statement_after_first_name():
    # KNOWN-BUG(TAG-OR): a later name in the debt list matches on any statement
    rows = pd.concat([FINANCIALS.drop(index=1), pd.DataFrame([_row("IS", "Long Term Debt", 5.0)])])
    steps = {s.label: s.value for s in MODELS["dcf"].calculate("abc", "2010Q2", rows, lambda t, d: 1.0, PARAMS).steps}
    assert steps["Long-term debt"] == 5.0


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
    assert steps["Growth rate"].value == 0.1 and "12 analysts" in steps["Growth rate"].formula
    assert steps["Year 1 free cash flow"].value == 88.0                     # 80 * 1.1, as in the worked example
    steps = {s.label: s for s in MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 1.0, params).steps}
    assert steps["Growth rate"].value == 0.09 and "default" in steps["Growth rate"].formula
    assert MODELS["dcf"].default_params()["growth"] is None


def test_fade_slides_growth_to_the_terminal_rate():
    no_fade = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, PARAMS)   # fade 0: the worked example
    assert not any(s.label.startswith("Post year") for s in no_fade.steps)

    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "fade": 1})
    steps = {s.label: s for s in result.steps}
    # year 2 grew 5%; year 3 halfway to the terminal 0%: 92.4 x 1.025 = 94.71, / 1.1^3 = 71.16
    assert steps["Post year 2 present value"].value == 71.16
    assert "years 3-3: growth 2.50%" in steps["Post year 2 present value"].formula
    # terminal from year 3: 947.1 / 1.1^3 = 711.57
    assert steps["Terminal present value"].value == 711.57
    assert steps["Company value"].value == 959.09   # 80.0 + 76.36 + 71.16 + 711.57 + 50 - 30
    assert steps["Value per share, exit multiple"].value == 110.14  # (71.16 x 12 + 227.52 + 20) / 10
    with pytest.raises(AnalysisError, match="Fade years cannot be negative"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "fade": -1})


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


def test_blank_discount_is_the_capm_cost_of_equity():
    days = []
    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0,
                                     {**PARAMS, "discount": None, "premium": 0.05},
                                     capm=lambda t, day: days.append((t, day)) or CAPM)
    steps = {s.label: s for s in result.steps}
    assert days == [("abc", date(2010, 6, 30))]             # as of the period end
    assert steps["Risk-free rate"].value == 0.04
    assert steps["Beta (adjusted)"].value == 1.2
    assert steps["Discount rate"].value == 0.1               # 0.04 + 1.2 x 0.05: the worked example's rate
    assert "CAPM" in steps["Discount rate"].formula
    assert steps["Company value"].value == 940.0            # same as test_worked_example


def test_discount_falls_back_to_nine_percent_without_prices():
    def no_prices(ticker, day):
        raise AnalysisError("ABC has 20 months of prices; beta needs at least 36.")
    for capm in (None, no_prices):
        result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, {**PARAMS, "discount": None}, capm=capm)
        step = next(s for s in result.steps if s.label == "Discount rate")
        assert step.value == 0.09 and step.formula.startswith("0.09 (default)")
    assert "beta needs at least 36" in step.formula


def test_given_discount_ignores_capm():
    result = MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0, PARAMS,
                                     capm=lambda t, day: pytest.fail("not asked"))
    assert next(s for s in result.steps if s.label == "Discount rate").formula == "given"


def test_capm_rate_must_exceed_terminal_growth():
    with pytest.raises(AnalysisError, match=r"discount rate \(0.1\) must exceed the terminal growth rate \(0.1\)"):
        MODELS["dcf"].calculate("abc", "2010Q2", FINANCIALS, lambda t, d: 50.0,
                                {**PARAMS, "discount": None, "premium": 0.05, "terminal_growth": 0.1}, capm=lambda t, day: CAPM)
