"""Yahoo Finance client (via yfinance).

`closing_price` is the PriceLookup passed to valuation models and the Graham rating; `splits`
lets ingest restate SEC per-share figures to today's share basis; `listing_history` gives the Graham rating its dividend record and first trading day. Services
never import this module; the CLI wires these functions in.
"""

import functools
import time
from datetime import date, timedelta

import yfinance as yf

from draupnir.models.errors import AnalysisError
from draupnir.models.graham import ListingHistory

LOOKAHEAD = timedelta(days=4)  # the date may fall on a weekend or holiday


def _symbol(ticker: str) -> str:
    """SEC ticker -> Yahoo symbol: share classes use a dash on Yahoo (BRK.B -> BRK-B)."""
    return ticker.upper().replace(".", "-")


def _with_close(history):
    """Rows that have a close (today's row has none until trading starts; an empty frame may lack the column)."""
    return history[history["Close"].notna()] if "Close" in history else history


@functools.lru_cache(maxsize=4096)
def closing_price(ticker: str, day: date) -> float:
    """Close on `day`, or on the first trading day within the next four days.

    Closes are split-adjusted (on today's share basis); SEC per-share figures are restated to the
    same basis at ingest, from `splits`.
    """
    history = yf.Ticker(_symbol(ticker)).history(start=day, end=day + LOOKAHEAD, auto_adjust=False)
    history = _with_close(history)
    if history.empty:
        raise AnalysisError(f"Yahoo Finance has no price for {ticker.upper()} from {day} to {day + LOOKAHEAD}.")
    return float(history["Close"].iloc[0])


@functools.lru_cache(maxsize=64)
def splits(ticker: str) -> tuple[tuple[date, float], ...]:
    """Stock splits as (date, ratio), e.g. (2020-08-31, 4.0) for a 4-for-1 split; () when Yahoo has
    no record of the ticker."""
    try:
        record = yf.Ticker(_symbol(ticker)).splits
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance split history for {ticker.upper()} is unavailable: {exc}") from exc
    if record is None:
        return ()
    return tuple((day.date(), float(ratio)) for day, ratio in record.items() if ratio > 0)


@functools.lru_cache(maxsize=64)
def listing_history(ticker: str) -> ListingHistory:
    """First trading day and dividends per share by calendar year, from Yahoo's full daily history.

    Years run from the first full calendar year on record to the current year. Choice: the current
    year is included only once a dividend has been paid in it, so early January does not read as
    "no dividend this year".
    """
    try:
        history = yf.Ticker(_symbol(ticker)).history(period="max", auto_adjust=False, actions=True)
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance history for {ticker.upper()} is unavailable: {exc}") from exc
    if history.empty:
        raise AnalysisError(f"Yahoo Finance has no trading history for {ticker.upper()}.")
    first = history.index[0].date()
    paid = history["Dividends"].groupby(history.index.year).sum() if "Dividends" in history else {}
    first_full_year = first.year if (first.month, first.day) <= (1, 7) else first.year + 1
    this_year = date.today().year
    dividends = {year: float(paid.get(year, 0.0)) for year in range(first_full_year, this_year + 1)}
    if dividends.get(this_year) == 0.0:
        del dividends[this_year]
    return ListingHistory(first_trade_date=first, dividends_by_year=dividends)


QUOTE_CACHE_SECONDS = 15 * 60


def latest_price(ticker: str) -> tuple[float, date]:
    """Latest close (during market hours: the latest price) and its date. Cached for 15 minutes."""
    return _latest_price(ticker.upper(), int(time.time() // QUOTE_CACHE_SECONDS))


@functools.lru_cache(maxsize=256)
def _latest_price(ticker: str, _time_bucket: int) -> tuple[float, date]:
    try:
        history = yf.Ticker(_symbol(ticker)).history(period="5d", auto_adjust=False)
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance price for {ticker} is unavailable: {exc}") from exc
    history = _with_close(history)
    if history.empty:
        raise AnalysisError(f"Yahoo Finance has no recent price for {ticker}.")
    return float(history["Close"].iloc[-1]), history.index[-1].date()
