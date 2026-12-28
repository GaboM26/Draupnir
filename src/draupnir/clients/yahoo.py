"""Yahoo Finance client (via yfinance).

`closing_price` is the PriceLookup passed to valuation models; `latest_price` is today's price (the
Graham rating's price tests use it); `splits` lets ingest restate SEC per-share figures to today's share basis; `listing_history` gives the Graham rating its dividend record and first trading day;
`industry_peers` gives the ratios page its industry and peers, `industry_companies` the financial
summary its related company; `warrant_price` prices a listed warrant
for Graham's warrant adjustment; `eps_consensus` gives the valuation models analysts' expected growth;
`fund_profile` gives a fund's (ETF's) category, costs, assets, sector weights and credit quality;
`quote_type` tells an exchange-traded fund from an operating company; `search` finds stocks and ETFs by name. Services
never import this module; the CLI wires these functions in.
"""

import functools
import logging
import math
import time
from datetime import date, timedelta

import yfinance as yf
from yfinance.data import YfData

from draupnir.models.errors import AnalysisError
from draupnir.models.fund import FundProfile
from draupnir.models.graham import ListingHistory
from draupnir.models.portfolio import Classification
from draupnir.models.search import FUND, STOCK, SearchHit
from draupnir.models.valuation import EpsConsensus

log = logging.getLogger(__name__)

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


@functools.lru_cache(maxsize=256)
def adjusted_closes(ticker: str, start: date, end: date):
    """Daily closes from `start` to `end` (inclusive), adjusted for splits and dividends (so returns
    between them are total returns), indexed by date. A CloseHistory for services/market.py."""
    try:
        history = yf.Ticker(_symbol(ticker)).history(start=start, end=end + timedelta(days=1), auto_adjust=True)
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance prices for {ticker.upper()} are unavailable: {exc}") from exc
    history = _with_close(history)
    if history.empty:
        raise AnalysisError(f"Yahoo Finance has no prices for {ticker.upper()} from {start} to {end}.")
    closes = history["Close"]
    closes.index = closes.index.tz_localize(None).date
    return closes


TREASURY_10Y = "^TNX"   # quoted in percent
LOOKBACK = timedelta(days=10)


@functools.lru_cache(maxsize=1024)
def treasury_yield(day: date) -> float:
    """10-year US Treasury yield at the last close on or before `day`, as a fraction (4.5% -> 0.045)."""
    history = _with_close(yf.Ticker(TREASURY_10Y).history(start=day - LOOKBACK, end=day + timedelta(days=1)))
    if history.empty:
        raise AnalysisError(f"Yahoo Finance has no 10-year Treasury yield from {day - LOOKBACK} to {day}.")
    return round(float(history["Close"].iloc[-1]) / 100, 4)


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


def industry_peers(ticker: str) -> tuple[str, tuple[str, ...]]:
    """Yahoo's industry for `ticker` and that industry's largest companies (Yahoo symbols, largest first)."""
    name, companies = industry_companies(ticker)
    return name, tuple(symbol for symbol, _ in companies)


@functools.lru_cache(maxsize=1024)
def industry_companies(ticker: str) -> tuple[str, tuple[tuple[str, float], ...]]:
    """Yahoo's industry for `ticker` and that industry's largest companies as (Yahoo symbol, market
    weight in the industry), largest first."""
    try:
        info = yf.Ticker(_symbol(ticker)).info
        key, name = info.get("industryKey"), info.get("industry")
        top = yf.Industry(key).top_companies if key else None
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance industry for {ticker.upper()} is unavailable: {exc}") from exc
    if not key or not name:
        raise AnalysisError(f"Yahoo Finance lists no industry for {ticker.upper()}.")
    if top is None or top.empty:
        raise AnalysisError(f"Yahoo Finance lists no companies in {name}.")
    weights = top["market weight"] if "market weight" in top else [None] * len(top)
    return name, tuple((str(symbol).lower(), float(weight) if weight is not None else 0.0)
                       for symbol, weight in zip(top.index, weights))


WARRANT_SUFFIXES = ("W", "WW", "-WT", "-WS")    # Nasdaq (fifth letter W; HTZ -> HTZWW) and NYSE forms on Yahoo


def warrant_price(ticker: str) -> tuple[str, float, date]:
    """(Yahoo symbol, latest price, its date) of `ticker`'s listed warrant. A candidate symbol counts
    only when Yahoo names the same company as for `ticker`, so an unrelated XYZW is never taken.
    Cached for 15 minutes."""
    return _warrant_price(ticker.upper(), int(time.time() // QUOTE_CACHE_SECONDS))


@functools.lru_cache(maxsize=256)
def _warrant_price(ticker: str, _time_bucket: int) -> tuple[str, float, date]:
    try:
        company = _name(_symbol(ticker))
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance has no listing for {ticker}: {exc}") from exc
    for suffix in WARRANT_SUFFIXES:
        symbol = _symbol(ticker) + suffix
        try:
            if company and _name(symbol) == company:
                price, day = _latest_price(symbol, _time_bucket)
                return symbol, price, day
        except Exception:  # noqa: BLE001 - a missing candidate symbol is expected; try the next
            log.debug("no warrant listed as %s", symbol, exc_info=True)
    raise AnalysisError(f"No listed warrant for {ticker} on Yahoo Finance")


def _name(symbol: str) -> str | None:
    info = yf.Ticker(symbol).info
    return info.get("longName") or info.get("shortName")


ESTIMATE_CACHE_SECONDS = 60 * 60


def eps_consensus(ticker: str) -> EpsConsensus:
    """Analysts' average EPS estimates for `ticker`. Cached for an hour."""
    return _eps_consensus(ticker.upper(), int(time.time() // ESTIMATE_CACHE_SECONDS))


@functools.lru_cache(maxsize=256)
def _eps_consensus(ticker: str, _time_bucket: int) -> EpsConsensus:
    try:
        record = yf.Ticker(_symbol(ticker))
        estimates = record.earnings_estimate
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance analyst estimates for {ticker} are unavailable: {exc}") from exc
    try:  # optional: without it, growth is derived from the EPS estimates
        growth = record.growth_estimates
    except Exception as exc:
        log.warning("Yahoo Finance growth estimates for %s are unavailable: %s", ticker, exc)
        growth = None
    try:
        this_year, next_year = estimates.loc["0y"], estimates.loc["+1y"]
        last_eps, next_eps = float(this_year["yearAgoEps"]), float(next_year["avg"])
        analysts = int(next_year["numberOfAnalysts"])
    except (AttributeError, KeyError, TypeError, ValueError):
        raise AnalysisError(f"Yahoo Finance has no analyst EPS estimates for {ticker}.") from None
    if math.isnan(last_eps) or math.isnan(next_eps):
        raise AnalysisError(f"Yahoo Finance has no analyst EPS estimates for {ticker}.")
    try:
        long_term = float(growth.loc["LTG", "stockTrend"])
    except (AttributeError, KeyError, TypeError, ValueError):
        long_term = math.nan
    this_eps = float(this_year["avg"])
    return EpsConsensus(last_eps, next_eps, analysts, None if math.isnan(long_term) else long_term,
                        None if math.isnan(this_eps) else this_eps)


SECTOR_NAMES = {  # Yahoo's sector keys -> the GICS-style names used elsewhere
    "realestate": "Real Estate", "consumer_cyclical": "Consumer Discretionary", "basic_materials": "Materials",
    "consumer_defensive": "Consumer Staples", "technology": "Information Technology",
    "communication_services": "Communication Services", "financial_services": "Financials",
    "utilities": "Utilities", "industrials": "Industrials", "energy": "Energy", "healthcare": "Health Care",
}


@functools.lru_cache(maxsize=1024)
def classification(ticker: str) -> Classification:
    """A stock's sector and industry on Yahoo, the same sectors as a fund's `sectors`. AnalysisError (not cached) when none."""
    try:
        info = yf.Ticker(_symbol(ticker)).info or {}
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance has no listing for {ticker.upper()}: {exc}") from exc
    key = (info.get("sectorKey") or "").replace("-", "_").replace("real_estate", "realestate")
    if key not in SECTOR_NAMES:
        raise AnalysisError(f"Yahoo Finance gives no sector for {ticker.upper()}.")
    return Classification(SECTOR_NAMES[key], info.get("industry"))


RATINGS = (("aaa", "AAA"), ("aa", "AA"), ("a", "A"), ("bbb", "BBB"), ("bb", "BB"), ("b", "B"),
           ("below_b", "Below B"), ("other", "Not rated / other"))   # Yahoo's bond_ratings keys, best first


@functools.lru_cache(maxsize=1024)
def quote_type(ticker: str) -> str:
    """Yahoo's kind of listing: "EQUITY", "ETF", "MUTUALFUND"... AnalysisError (not cached) when Yahoo does not
    say, as when it rate-limits with an empty answer."""
    try:
        kind = (yf.Ticker(_symbol(ticker)).info or {}).get("quoteType")
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance has no listing for {ticker.upper()}: {exc}") from exc
    if not kind:
        raise AnalysisError(f"Yahoo Finance gives no listing type for {ticker.upper()}.")
    return kind


_SEARCH_KINDS = {"EQUITY": STOCK, "ETF": FUND}
SEARCH_TIMEOUT_SECONDS = 8
SEARCH_RESULTS = 20     # asked for, since futures, options and foreign listings among them are dropped


def search(text: str) -> tuple[SearchHit, ...]:
    """Stocks and ETFs matching a ticker or a name, in Yahoo's order; foreign listings included. Cached for an hour.
    AnalysisError (not cached) when Yahoo cannot be reached or gives a faulty answer."""
    return _search(text, int(time.time() // ESTIMATE_CACHE_SECONDS))


@functools.lru_cache(maxsize=1024)
def _search(text: str, _time_bucket: int) -> tuple[SearchHit, ...]:
    try:
        found = yf.Search(text, max_results=SEARCH_RESULTS, news_count=0, lists_count=0, timeout=SEARCH_TIMEOUT_SECONDS)
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        YfData.cache_get.cache_clear()
        raise AnalysisError(f"Yahoo Finance's search failed: {exc}") from exc
    if "quotes" not in found.response:     # yfinance turns an answer it cannot read into an empty one,
        YfData.cache_get.cache_clear()     # and would give the same one again
        raise AnalysisError("Yahoo Finance's search gave a faulty answer.")
    return tuple(SearchHit(q["symbol"].lower(), q.get("longname") or q.get("shortname") or q["symbol"],
                           _SEARCH_KINDS[q["quoteType"]])
                 for q in found.quotes if q.get("symbol") and q.get("quoteType") in _SEARCH_KINDS)


def fund_profile(ticker: str) -> FundProfile:
    """Yahoo's profile of a fund: category, family, expense ratio, turnover, assets, NAV, yield, the
    holdings' P/E, P/B, P/S and P/CF, sector weights and asset classes. Cached for an hour."""
    return _fund_profile(ticker.upper(), int(time.time() // ESTIMATE_CACHE_SECONDS))


@functools.lru_cache(maxsize=64)
def _fund_profile(ticker: str, _time_bucket: int) -> FundProfile:
    try:
        record = yf.Ticker(_symbol(ticker))
        info = record.info or {}
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        raise AnalysisError(f"Yahoo Finance has no profile for {ticker}: {exc}") from exc
    try:  # optional: a fund without Yahoo's fund data still has its quote profile
        funds = record.funds_data
        overview, operations, sectors = funds.fund_overview or {}, funds.fund_operations, funds.sector_weightings or {}
        holdings, ratings, assets = funds.equity_holdings, funds.bond_ratings or {}, funds.asset_classes or {}
    except Exception as exc:  # yfinance raises many types for network and parsing failures
        log.warning("Yahoo Finance fund data for %s is unavailable: %s", ticker, exc)
        overview, operations, sectors, holdings, ratings, assets = {}, None, {}, None, {}, {}
    expense = _operation(operations, "Annual Report Expense Ratio")
    if expense is None and _number(info.get("netExpenseRatio")) is not None:
        expense = _number(info.get("netExpenseRatio")) / 100   # quoted in percent
    return FundProfile(
        name=info.get("longName") or info.get("shortName"),
        category=overview.get("categoryName") or info.get("category"),
        family=overview.get("family") or info.get("fundFamily"),
        expense_ratio=expense,
        turnover=_operation(operations, "Annual Holdings Turnover"),
        total_assets=_number(info.get("totalAssets")),
        nav=_number(info.get("navPrice")),
        distribution_yield=_number(info.get("yield")),
        pe=_multiple(holdings, "Price/Earnings") or _number(info.get("trailingPE")),
        pb=_multiple(holdings, "Price/Book"),
        ps=_multiple(holdings, "Price/Sales"),
        pcf=_multiple(holdings, "Price/Cashflow"),
        sectors=tuple(sorted(((SECTOR_NAMES.get(key, key.replace("_", " ").title()), weight)
                              for key, value in sectors.items() if (weight := _number(value))),
                             key=lambda item: item[1], reverse=True)),
        credit_quality=tuple((label, weight) for key, label in RATINGS
                             if (weight := _number(ratings.get(key))) is not None and abs(weight) >= 0.0005),
        us_government=_number(ratings.get("us_government")) or None,
        stock_share=_number(assets.get("stockPosition")),
        bond_share=_number(assets.get("bondPosition")),
        cash_share=_number(assets.get("cashPosition")),
        other_share=_share_sum(assets, "preferredPosition", "convertiblePosition", "otherPosition"),
    )


def _share_sum(assets: dict, *keys: str) -> float | None:
    found = [value for key in keys if (value := _number(assets.get(key))) is not None]
    return sum(found) if found else None


def _operation(operations, row: str) -> float | None:
    """The fund's own column of a Yahoo fund table (the other is the category average)."""
    try:
        return _number(operations.loc[row].iloc[0])
    except (AttributeError, KeyError, IndexError):
        return None


def _multiple(holdings, row: str) -> float | None:
    """A price multiple of the fund's holdings. Yahoo's equity-holdings table holds the inverse
    (earnings, book, sales or cash flow per dollar of price: 0.045 = P/E 22.2)."""
    ratio = _operation(holdings, row)
    return 1 / ratio if ratio and ratio > 0 else None


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number
