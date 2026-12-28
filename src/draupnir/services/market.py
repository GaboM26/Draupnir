"""Beta against the market, the CAPM cost of equity and the correlation of two securities.

  monthly return   r[m] = close[m] / close[m - 1] - 1, close = last adjusted close of month m
                   (adjusted for splits and dividends, so returns are total returns)
  raw beta         covariance(r_stock, r_market) / variance(r_market), over the last WINDOW_MONTHS
                   months both have (at least MIN_MONTHS)
  correlation      covariance(r_a, r_b) / (standard deviation of r_a x standard deviation of r_b) (Pearson), over the
                   same window as beta
  adjusted beta    2/3 x raw + 1/3 (Blume 1971, Bloomberg's convention: betas drift toward 1)
  cost of equity   risk_free + adjusted beta x equity risk premium      (CAPM)
  WACC             E/(D+E) x cost of equity + D/(D+E) x cost of debt x (1 - tax rate)
                   E = equity at market value, D = debt; interest is tax-deductible, hence (1 - tax rate)

The market is SPY (an S&P 500 fund), so its returns include dividends like the stock's. The risk-free
rate is the 10-year US Treasury yield. Pure: prices come in as callables.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta

import pandas as pd

from draupnir.models.correlation import Correlation, MonthReturns
from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import Beta, CapmInputs

MARKET = "SPY"
WINDOW_MONTHS = 60
MIN_MONTHS = 36
EQUITY_RISK_PREMIUM = 0.05   # Kroll's recommended US equity risk premium (5.0% since September 2025)

CloseHistory = Callable[[str, date, date], pd.Series]
"""(symbol, start, end) -> daily adjusted closes indexed by date; AnalysisError when there are none."""

RiskFreeLookup = Callable[[date], float]
"""day -> 10-year US Treasury yield on that day (or the next trading day), as a fraction."""


def capm_inputs(ticker: str, day: date, closes: CloseHistory, risk_free: RiskFreeLookup) -> CapmInputs:
    """`ticker`'s beta over the WINDOW_MONTHS months up to `day`, and the risk-free rate on `day`."""
    start = window_start(day)
    stock = monthly_returns(closes(ticker, start, day))
    market = monthly_returns(closes(MARKET, start, day))
    found = beta(ticker, stock, market)
    return CapmInputs(replace(found, last=min(found.last, day)), risk_free(day), day)   # the last month may be partial


def correlation(ticker: str, other: str, day: date, closes: CloseHistory) -> Correlation:
    """How closely the monthly returns of `ticker` and `other` moved together over the window up to `day`."""
    start = window_start(day)
    joined = _shared_months(monthly_returns(closes(ticker, start, day)), monthly_returns(closes(other, start, day)))
    if len(joined) < MIN_MONTHS:
        raise AnalysisError(f"{ticker.upper()} and {other.upper()} share {len(joined)} months of prices; "
                            f"a correlation needs at least {MIN_MONTHS}.")
    for name, column in ((ticker, "first"), (other, "second")):
        if joined[column].std() == 0:
            raise AnalysisError(f"{name.upper()}'s price never moved, so it has no correlation with anything.")
    return Correlation(ticker, other, float(joined["first"].corr(joined["second"])),
                       tuple(MonthReturns(min(month.end_time.date(), day), float(a), float(b))
                             for month, a, b in zip(joined.index, joined["first"], joined["second"])))


def window_start(day: date) -> date:
    """The first day of prices to ask for, so that the window up to `day` has WINDOW_MONTHS returns."""
    return (pd.Timestamp(day) - pd.DateOffset(months=WINDOW_MONTHS + 1)).date() - timedelta(days=7)


def monthly_returns(closes: pd.Series) -> pd.Series:
    """Daily closes -> returns between month-end closes, indexed by month-end. The last month may be
    partial (it ends on the last close given)."""
    month_end = closes.groupby(pd.DatetimeIndex(closes.index).to_period("M")).last()
    return month_end.pct_change().dropna()


def _shared_months(first: pd.Series, second: pd.Series) -> pd.DataFrame:
    """The last WINDOW_MONTHS months both have, in the columns "first" and "second"."""
    joined = pd.concat([first.rename("first"), second.rename("second")], axis=1, join="inner").dropna()
    return joined.tail(WINDOW_MONTHS)


def beta(ticker: str, stock: pd.Series, market: pd.Series) -> Beta:
    joined = _shared_months(stock, market)
    if len(joined) < MIN_MONTHS:
        raise AnalysisError(f"{ticker.upper()} has {len(joined)} months of prices; beta needs at least {MIN_MONTHS}.")
    raw = float(joined["first"].cov(joined["second"]) / joined["second"].var())
    return Beta(round(raw, 2), round(2 / 3 * raw + 1 / 3, 2), len(joined),
                joined.index[0].end_time.date(), joined.index[-1].end_time.date(), MARKET)


def cost_of_equity(inputs: CapmInputs, premium: float) -> tuple[float, str]:
    """CAPM: (rate, formula), rounded so the formula reproduces it."""
    rate = round(inputs.risk_free + inputs.beta.adjusted * premium, 4)
    return rate, f"{inputs.risk_free} (risk-free) + {inputs.beta.adjusted} (adjusted beta) x {premium} (premium)"


def wacc(equity: float, debt: float, equity_rate: float, debt_rate: float, tax_rate: float) -> tuple[float, str]:
    """Weighted average cost of capital: (rate, formula), rounded so the formula reproduces it."""
    equity_weight = round(equity / (equity + debt), 4)
    debt_weight = round(1 - equity_weight, 4)
    rate = round(equity_weight * equity_rate + debt_weight * debt_rate * (1 - tax_rate), 4)
    return rate, (f"{equity_weight} (equity weight) x {equity_rate} + {debt_weight} (debt weight) x {debt_rate} "
                  f"x (1 - {tax_rate})")
