from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Beta, CapmInputs
from draupnir.services.valuation import MODELS
from draupnir.services.eps import measured_growth
from draupnir.services.returns import growth_needed


def _eps(data_date, fy, fq, value, stmt="IS", qtrs="0"):
    return {"stmt": stmt, "tag_renamed": "EPS (Diluted)", "value": value, "data_date": data_date,
            "fy": fy, "fq": fq, "qtrs": qtrs}


FINANCIALS = pd.DataFrame([
    _eps("20050930", "2005", "Q3", 9.0),    # before the five-year window
    _eps("20090930", "2009", "Q3", 0.25),
    _eps("20091231", "2009", "Q4", 0.75),
    _eps("20100331", "2010", "Q1", 0.5),
    _eps("20100630", "2010", "Q2", 0.0),
    _eps("20100930", "2010", "Q3", 1.0),
    _eps("20101231", "2010", "Q4", 1.5),
    _eps("20101231", "2010", "FY", 4.0, qtrs="4"),
    _eps("20110331", "2011", "Q1", 2.0),    # after the requested period
])


def test_worked_example():
    calls = []
    result = MODELS["pe"].calculate(
        "abc", "2010Q4", FINANCIALS, lambda t, d: calls.append(d) or 20.0, {"years": 2, "max_pe": None, "growth": 0.1, "discount": 0.1}
    )
    steps = {s.label: s.value for s in result.steps}
    assert steps["Average EPS, last year (year 0)"] == 3.0  # 1.5 + 1.0 + 0.0 + 0.5; only one full year loaded
    # P/E on each quarter's trailing EPS: 2010Q4 20/3.0, 2010Q3 20/2.25, 2010Q2 20/1.5;
    # earlier quarters lack four consecutive quarters (2005Q3 is years away)
    assert _pe_quarters(result) == ["2010Q4", "2010Q3", "2010Q2"]
    assert steps["2010Q3 P/E"] == 8.89
    assert steps["Median P/E"] == 8.89                     # median(6.67, 8.89, 13.33)
    assert steps["EPS, year 2"] == 3.63                    # 3.0 -> 3.3 -> 3.63
    assert steps["Value in 2 years"] == 32.27              # 3.63 * 8.89
    assert result.intrinsic_value == 26.67                 # 32.27 / 1.21
    assert {s.key: s.value for s in result.steps if s.key} == {
        "first_eps": 3.0, "growth": 0.1, "discount": 0.1, "max_pe": 25, "sale_pe": 8.89, "years": 2}
    assert len(calls) == 4                                 # current price + one per P/E quarter
    assert result.current_price == 20.0


def test_loss_quarters_have_no_pe():
    params = {"years": 1, "max_pe": None, "growth": 0, "discount": 0}
    q3_loss = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["data_date"] != "20100930", -1.5))
    result = MODELS["pe"].calculate("abc", "2010Q4", q3_loss, lambda t, d: 10.0, params)
    assert _pe_quarters(result) == ["2010Q4", "2010Q2"]   # EPS for the year to 2010Q3 (-0.25) is a loss
    all_losses = FINANCIALS.assign(value=-1.0)
    with pytest.raises(AnalysisError, match="a loss"):
        MODELS["pe"].calculate("abc", "2010Q4", all_losses, lambda t, d: 10.0, params)


def _pe_quarters(result):
    return [s.label.removesuffix(" P/E") for s in result.steps if s.label[:4].isdigit()]


def test_no_eps():
    with pytest.raises(AnalysisError, match="EPS"):
        MODELS["pe"].calculate("abc", "2010Q2", FINANCIALS.iloc[[4]], lambda t, d: 1.0, {"years": 1, "max_pe": None, "growth": 0, "discount": 0})


def _years_of_quarters(first_year, last_year, eps_by_year):
    """Calendar quarters Q1..Q4 of each year, each a quarter of that year's EPS, plus the 10-K's full year."""
    ends = ("0331", "0630", "0930", "1231")
    years = range(first_year, last_year + 1)
    return pd.DataFrame([_eps(f"{y}{ends[q]}", str(y), f"Q{q + 1}", eps_by_year[y] / 4) for y in years for q in range(4)]
                        + [_eps(f"{y}1231", str(y), "FY", eps_by_year[y], qtrs="4") for y in years])


def test_three_year_average_and_growth_from_history():
    # Annual EPS 1.0 in 2011-2013, then rising: three-year average 1.0 (to 2013Q4) -> 2.0 (to 2020Q4)
    eps = {2011: 1.0, 2012: 1.0, 2013: 1.0, 2014: 1.2, 2015: 1.4, 2016: 1.5, 2017: 1.6,
           2018: 1.8, 2019: 2.0, 2020: 2.2}
    rows = _years_of_quarters(2011, 2020, eps)
    params = MODELS["pe"].parse_params({"years": "1", "discount": "0.1"})   # growth left at "from history"
    assert params["growth"] is None
    result = MODELS["pe"].calculate("abc", "2020Q4", rows, lambda t, d: 40.0, params)
    steps = {s.label: s for s in result.steps}
    assert steps["Average EPS, last 3 years (year 0)"].value == 2.0          # (2.2 + 2.0 + 1.8) / 3
    assert steps["2020Q4 P/E"].value == 20.0                                 # 40 / 2.0, not 40 / 2.2
    assert steps["Growth rate"].value == 0.1041                          # (2.0 / 1.0)^(1/7) - 1
    assert steps["EPS, year 1"].value == 2.21                                # 2.0 * 1.1041


def test_growth_from_history_is_held_to_limits_and_falls_back():
    params = {"years": 1, "max_pe": None, "growth": None, "discount": 0.1}
    tenfold = {y: (1.0 if y <= 2013 else 10.0) for y in range(2011, 2021)}
    steps = {s.label: s for s in MODELS["pe"].calculate(
        "abc", "2020Q4", _years_of_quarters(2011, 2020, tenfold), lambda t, d: 40.0, params).steps}
    assert steps["Growth rate"].value == 0.2
    assert "held to" in steps["Growth rate"].formula
    short = _years_of_quarters(2016, 2020, tenfold)                          # five years: not measurable
    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", short, lambda t, d: 40.0, params).steps}
    assert steps["Growth rate"].value == 0.09 and steps["Growth rate"].fallback
    assert "default" in steps["Growth rate"].formula


def test_one_loss_year_is_averaged_out():
    eps = {2018: 3.0, 2019: 3.0, 2020: -1.0}
    result = MODELS["pe"].calculate("abc", "2020Q4", _years_of_quarters(2018, 2020, eps), lambda t, d: 30.0,
                                    {"years": 1, "max_pe": None, "growth": 0.0, "discount": 0.0})
    steps = {s.label: s.value for s in result.steps}
    assert steps["Average EPS, last 3 years (year 0)"] == 1.67              # (-1 + 3 + 3) / 3
    assert result.intrinsic_value == round(steps["Median P/E"] * 1.67, 2)   # positive despite the loss year


def test_growth_defaults_to_analysts_consensus_for_the_latest_period():
    from draupnir.models.valuation import EpsConsensus

    eps = {y: 1.0 for y in range(2011, 2021)}
    rows = _years_of_quarters(2011, 2020, eps)
    params = {"years": 1, "max_pe": None, "growth": None, "discount": 0.0}
    consensus = lambda ticker: EpsConsensus(last_year_eps=4.0, next_year_eps=4.84, analysts=12)

    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", rows, lambda t, d: 40.0, params, consensus).steps}
    assert steps["Growth rate"].value == 0.1                                 # (4.84 / 4.0)^(1/2) - 1
    assert "12 analysts" in steps["Growth rate"].formula
    assert steps["EPS, year 1"].value == 1.1

    five_year = lambda ticker: EpsConsensus(4.0, 4.84, 12, long_term_growth=0.35)
    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", rows, lambda t, d: 40.0, params, five_year).steps}
    assert steps["Growth rate"].value == 0.2 and "five-year" in steps["Growth rate"].formula   # held to 20%

    past = {s.label: s for s in MODELS["pe"].calculate("abc", "2019Q4", rows, lambda t, d: 40.0, params, consensus).steps}
    assert past["Growth rate"].value == 0.09 and "past period" in past["Growth rate"].formula   # history (too short: 9%)

    def none(ticker):
        raise AnalysisError("Yahoo Finance has no analyst EPS estimates for ABC.")
    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", rows, lambda t, d: 40.0, params, none).steps}
    assert steps["Growth rate"].value == 0.0 and "no analyst EPS estimates" in steps["Growth rate"].formula
    loss = lambda ticker: EpsConsensus(-1.0, 0.5, 3)
    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", rows, lambda t, d: 40.0, params, loss).steps}
    assert "includes a loss" in steps["Growth rate"].formula


def test_blank_discount_is_the_capm_cost_of_equity():
    capm = CapmInputs(Beta(1.3, 1.2, 60, date(2005, 12, 31), date(2010, 12, 31), "SPY"), 0.04, date(2010, 12, 31))
    days = []
    result = MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 20.0,
                                    {"years": 2, "max_pe": None, "growth": 0.1, "discount": None, "premium": 0.05},
                                    capm=lambda t, day: days.append(day) or capm)
    steps = {s.label: s for s in result.steps}
    assert days == [date(2010, 12, 31)]                     # as of the period end
    assert steps["Discount rate"].value == 0.1              # 0.04 + 1.2 x 0.05
    assert result.intrinsic_value == 26.67                  # same as test_worked_example at 10%
    no_prices = MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 20.0,
                                       {**MODELS["pe"].default_params(), "years": 2, "growth": 0.1})
    assert no_prices.intrinsic_value == 27.16              # 32.27 / 1.09^2
    assert next(s for s in no_prices.steps if s.label == "Discount rate" and s.fallback).value == 0.09


def test_warning_when_cost_of_equity_is_assumed():
    result = MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 20.0,
                                    {"years": 2, "max_pe": None, "growth": 0.1, "discount": None, "premium": 0.05})
    assert [(w.title, w.text) for w in result.warnings] == [
        ("Cost of equity assumed at 9%", "Cost of equity assumed at 9%, not measured from the market: no market prices on this server.")]
    given = MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 20.0, {"years": 2, "max_pe": None, "growth": 0.1, "discount": 0.1})
    assert given.warnings == ()


def test_one_off_charge_does_not_move_a_growth_window():
    # As the previous test, but FY2012 hit by a one-off charge (EPS 0.1): the median of 2011-2013 stays 1.0.
    # With averages the start would be 0.7 and growth 16.18%.
    eps = {2011: 1.0, 2012: 0.1, 2013: 1.0, 2014: 1.2, 2015: 1.4, 2016: 1.5, 2017: 1.6,
           2018: 1.8, 2019: 2.0, 2020: 2.2}
    growth, how = measured_growth(_years_of_quarters(2011, 2020, eps), "20201231")
    assert growth == 0.1041 and how.startswith("(2.0 / 1.0)^(1/7) - 1 (median 10-K EPS")


def test_the_sale_is_at_no_more_than_the_industrys_limit():
    def value(sic=None, **given):
        return MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 100.0,      # median P/E 44.44
                                      {"years": 2, "max_pe": None, "growth": 0.1, "discount": 0.1, **given}, sic=sic)
    software = value(7372)
    assert software.intrinsic_value == 105.0 and software.projection.exit_multiple == 35    # 3.63 x 35 / 1.21
    assert any("median past P/E is 44.44; the sale is limited to 35" in w.text and "SEC code 7372" in w.text for w in software.warnings)
    assert value().projection.exit_multiple == 25                                           # no code: the default
    unlimited = value(7372, max_pe=60)
    assert unlimited.projection.exit_multiple == 44.44 and not any("limited" in w.text for w in unlimited.warnings)
    with pytest.raises(AnalysisError, match="max_pe must be positive"):
        value(max_pe=0)


def test_growth_needed_is_the_growth_that_gives_the_price():
    def value(growth):
        return MODELS["pe"].calculate("abc", "2010Q4", FINANCIALS, lambda t, d: 20.0,
                                      {"years": 2, "max_pe": None, "growth": growth, "discount": 0.1})
    result = value(0.1)
    assert growth_needed(result.intrinsic_value, result.projection) == pytest.approx(0.1, abs=3e-3)    # cents rounding
    assert value(growth_needed(40.0, result.projection)).intrinsic_value == pytest.approx(40.0, abs=0.1)
