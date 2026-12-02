import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services.valuation import MODELS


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
        "abc", "2010Q4", FINANCIALS, lambda t, d: calls.append(d) or 20.0, {"years": 2, "growth": 0.1, "discount": 0.1}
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
    assert len(calls) == 4                                 # current price + one per P/E quarter
    assert result.current_price == 20.0


def test_loss_quarters_have_no_pe():
    params = {"years": 1, "growth": 0, "discount": 0}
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
        MODELS["pe"].calculate("abc", "2010Q2", FINANCIALS.iloc[[4]], lambda t, d: 1.0, {"years": 1, "growth": 0, "discount": 0})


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
    assert steps["EPS growth rate"].value == 0.1041                          # (2.0 / 1.0)^(1/7) - 1
    assert steps["EPS, year 1"].value == 2.21                                # 2.0 * 1.1041


def test_growth_from_history_is_held_to_limits_and_falls_back():
    params = {"years": 1, "growth": None, "discount": 0.1}
    tenfold = {y: (1.0 if y <= 2013 else 10.0) for y in range(2011, 2021)}
    steps = {s.label: s for s in MODELS["pe"].calculate(
        "abc", "2020Q4", _years_of_quarters(2011, 2020, tenfold), lambda t, d: 40.0, params).steps}
    assert steps["EPS growth rate"].value == 0.2
    assert "held to" in steps["EPS growth rate"].formula
    short = _years_of_quarters(2016, 2020, tenfold)                          # five years: not measurable
    steps = {s.label: s for s in MODELS["pe"].calculate("abc", "2020Q4", short, lambda t, d: 40.0, params).steps}
    assert steps["EPS growth rate"].value == 0.09
    assert "default" in steps["EPS growth rate"].formula


def test_one_loss_year_is_averaged_out():
    eps = {2018: 3.0, 2019: 3.0, 2020: -1.0}
    result = MODELS["pe"].calculate("abc", "2020Q4", _years_of_quarters(2018, 2020, eps), lambda t, d: 30.0,
                                    {"years": 1, "growth": 0.0, "discount": 0.0})
    steps = {s.label: s.value for s in result.steps}
    assert steps["Average EPS, last 3 years (year 0)"] == 1.67              # (-1 + 3 + 3) / 3
    assert result.intrinsic_value == round(steps["Median P/E"] * 1.67, 2)   # positive despite the loss year
