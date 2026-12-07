from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Beta, CapmInputs
from draupnir.services import market

MARKET_RETURNS = [0.02, -0.01, 0.03, -0.02, 0.01, 0.04, -0.03, 0.0] * 8   # 64 months


def _closes(returns, start="2021-01-29", drift=0.0, scale=1.0):
    """Daily closes: two days a month, the month-end close moving by drift + scale x each return."""
    ends = pd.date_range(start, periods=len(returns) + 1, freq="ME")
    level, rows = 100.0, {ends[0].date(): 100.0}
    for end, r in zip(ends[1:], returns):
        rows[(end - pd.Timedelta(days=10)).date()] = level * 1.5      # mid-month noise: not a month-end
        level *= 1 + drift + scale * r
        rows[end.date()] = level
    return pd.Series(rows)


def test_beta_worked_example():
    # stock = 0.5% + 2 x market each month: raw beta 2.0, adjusted 2/3 x 2 + 1/3 = 1.67
    closes = {"SPY": _closes(MARKET_RETURNS), "abc": _closes(MARKET_RETURNS, drift=0.005, scale=2.0)}
    seen = []
    inputs = market.capm_inputs("abc", date(2026, 5, 31), lambda s, start, end: seen.append((s, start, end)) or closes[s],
                                lambda day: 0.045)
    assert inputs.beta == Beta(2.0, 1.67, 60, date(2021, 6, 30), date(2026, 5, 31), "SPY")   # the last 60 of 64
    assert inputs.risk_free == 0.045 and inputs.day == date(2026, 5, 31)
    assert seen[0] == ("abc", date(2021, 4, 23), date(2026, 5, 31))   # 61 months back, less a week
    assert market.cost_of_equity(inputs, 0.05) == (0.1285, "0.045 (risk-free) + 1.67 (adjusted beta) x 0.05 (premium)")


def test_monthly_returns_use_the_last_close_of_each_month():
    closes = pd.Series({date(2026, 1, 15): 90.0, date(2026, 1, 30): 100.0, date(2026, 2, 27): 110.0, date(2026, 3, 6): 99.0})
    returns = market.monthly_returns(closes)
    assert list(returns.round(4)) == [0.1, -0.1]          # March is partial: up to March 6


def test_too_few_months_is_an_analysis_error():
    short = _closes(MARKET_RETURNS[:20])
    with pytest.raises(AnalysisError, match="ABC has 20 months of prices; beta needs at least 36"):
        market.capm_inputs("abc", date(2022, 9, 30), lambda s, start, end: short, lambda day: 0.04)
