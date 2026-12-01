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
    assert steps["EPS, last 12 months (year 0)"] == 3.0  # 1.5 + 1.0 + 0.0 + 0.5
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
    q3_loss = FINANCIALS.assign(value=FINANCIALS["value"].where(FINANCIALS["data_date"] != "20100930", -5.0))
    result = MODELS["pe"].calculate("abc", "2010Q4", q3_loss, lambda t, d: 10.0, params)
    assert _pe_quarters(result) == ["2010Q2"]   # trailing EPS at 2010Q4 (-3.0) and 2010Q3 (-3.75) is a loss
    all_losses = FINANCIALS.assign(value=-1.0)
    with pytest.raises(AnalysisError, match="positive trailing EPS"):
        MODELS["pe"].calculate("abc", "2010Q4", all_losses, lambda t, d: 10.0, params)


def _pe_quarters(result):
    return [s.label.removesuffix(" P/E") for s in result.steps if s.label[:4].isdigit()]


def test_no_eps():
    with pytest.raises(AnalysisError, match="EPS"):
        MODELS["pe"].calculate("abc", "2010Q2", FINANCIALS.iloc[[4]], lambda t, d: 1.0, {"years": 1, "growth": 0, "discount": 0})
