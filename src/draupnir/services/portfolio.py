"""A portfolio's concentration and risk: a brokerage positions export in, a PortfolioReport out.

  weight             position value / portfolio value (cash included)
  Herfindahl (HHI)   sum of squared weights of the securities, renormalized without cash; 1 / HHI = effective
                     number of positions (how many equal positions would be as concentrated). A fund counts as one.
  backtest           today's weights held fixed over the last WINDOW_MONTHS months of monthly total returns
                     (market.monthly_returns); cash earns the T-bill rate. It describes the positions held now,
                     not the account's past trades.
  risk-free rate     13-week T-bill yield (^IRX), each month's average, /12 for a monthly rate
  Sharpe             mean monthly excess return x 12 / (standard deviation of monthly excess returns x sqrt 12)
  Sortino            mean monthly excess return x 12 / (downside deviation x sqrt 12), downside deviation =
                     root mean square of the excess returns below zero
  beta               market.beta against SPY (raw and Blume-adjusted)
  Jensen's alpha     (mean excess return - beta x the market's mean excess return) x 12
  Treynor            mean excess return x 12 / beta
  tracking error     standard deviation of (return - market return) x sqrt 12; information ratio = mean of
                     that difference x 12 / tracking error
  max drawdown       largest fall of the growth of $1 from a month-end peak
  VaR 95%            historical monthly value at risk: minus the 5th percentile of monthly returns (0 when
                     that month is a gain)
  risk share         weight x covariance(position, portfolio) / variance(portfolio): each position's share of the
                     portfolio's variance (the shares sum to 1)
  breakdown          weights by sector: a stock in its SEC industry's sector (industry.sector), a fund spread over
                     Yahoo's sector weights of its stocks and its bonds, cash and other assets; cash on its own; what
                     SEC or Yahoo say nothing about has no sector data

  a fund             the same tools for one fund: `fund_breakdown` opens Yahoo's sector weights onto its largest holdings,
                     in Yahoo's sectors so that they add up; `fund_backtest` is a portfolio of the fund alone

A holding Yahoo cannot price, or with fewer than market.MIN_MONTHS months of prices, is left out of the backtest
(named on the page) and the others are scaled up to its weight; without the market's or the T-bill's prices
there is no backtest. Holdings, weights and concentration need no prices and are always shown.

Pure: prices come in as callables (market.CloseHistory).
"""

import csv
import io
import math
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.fund import FundProfile, FundSummary
from draupnir.models.portfolio import (Backtest, Breakdown, Classification, FundBreakdown, Holding, Metrics, Part, Portfolio,
                                       PortfolioReport, PortfolioWarning, Position, Sector)
from draupnir.services import market

RISK_FREE = "^IRX"      # 13-week Treasury bill yield, quoted in percent

# Concentration thresholds. A single stock above 10% of a portfolio is the usual definition of a concentrated
# position; above 20% one company's bad year is the portfolio's bad year. Most of the diversification benefit of
# holding stocks comes with about 15-30 of them (Evans and Archer 1968; Statman 1987), so fewer than 10 effective
# positions leaves most company-specific risk in place.
CONCENTRATED = 0.10
HIGHLY_CONCENTRATED = 0.20
FEW_POSITIONS = 10
RISK_DOMINANT = 0.5     # one position driving over half of the portfolio's variance

MAX_POSITIONS = 100     # distinct securities: each costs Yahoo requests during the upload's request

CASH = "Cash"
BONDS = "Bonds"
OTHER_ASSETS = "Other assets"
NO_SECTOR = "No sector data"
ROUNDING = 0.0005       # parts of a fund this small are rounding, not shown
NO_INDUSTRY = "No SEC industry"
OTHER_HOLDINGS = "Other holdings"
LOOKUP_WORKERS = 8      # sector lookups at once (SEC, Yahoo)

Classify = Callable[[str], Classification]
"""ticker -> its sector and SEC industry; AnalysisError when SEC does not list it."""
FundProfiles = Callable[[str], FundProfile]
"""fund ticker -> Yahoo's profile (sector weights of its stocks, asset classes); AnalysisError when Yahoo has none."""
FundCheck = Callable[[str], bool]
"""ticker -> whether it is a fund (ETF, mutual fund); AnalysisError when unknown."""
ListedCheck = Callable[[str], bool]
"""ticker ('BRK.B' style) -> whether SEC lists it."""


# ---------------------------------------------------------------------------------------------- the export

REQUIRED_COLUMNS = ("Symbol", "Description", "Current value")
_CLASS = re.compile(r"\bCL(?:ASS)?\s+([A-Z])\b")
_TICKER = re.compile(r"[A-Z]{1,5}(\.[A-Z])?")
_DOWNLOADED = re.compile(r"Date downloaded\s+([A-Za-z]{3}-\d{2}-\d{4})")


def parse_positions(text: str, is_listed: ListedCheck | None = None) -> Portfolio:
    """A positions export (Fidelity's "Portfolio_Positions" CSV: one row per account and symbol, money-market
    symbols ending in "**", legal notes after the table) -> a Portfolio, lots of one symbol across accounts summed.
    Options and other contracts are set aside in `skipped`. `is_listed` tells share classes written without
    their dot (BRKB) from plain tickers; without it symbols are kept as written. AnalysisError when it is not
    such a file, or it holds more than MAX_POSITIONS securities."""
    text = text.lstrip("﻿")
    rows = csv.DictReader(io.StringIO(text))
    if rows.fieldnames is None or any(column not in rows.fieldnames for column in REQUIRED_COLUMNS):
        raise AnalysisError("This is not a positions export: it needs the columns "
                            + ", ".join(REQUIRED_COLUMNS) + ".")
    found: dict[str | None, Position] = {}
    skipped: list[Position] = []
    for row in rows:
        value = _number(row.get("Current value"))
        if value is None:   # the blank line and legal notes after the table
            continue
        symbol = _symbol(row.get("Symbol") or "", row.get("Description") or "", is_listed)
        position = Position(symbol, (row.get("Description") or "").strip() if symbol else "Cash and money market",
                            _number(row.get("Quantity")) if symbol else None,
                            _number(row.get("Last price")) if symbol else None, value,
                            _number(row.get("Cost basis total")) if symbol else None)
        if symbol is not None and not _TICKER.fullmatch(symbol):
            skipped.append(position)    # options and other contracts: no price history to analyze
            continue
        if symbol in found:
            position = _combine(found[symbol], position)
        found[symbol] = position
    if not found:
        raise AnalysisError("The positions export lists no stocks, funds or cash to analyze.")
    if sum(symbol is not None for symbol in found) > MAX_POSITIONS:
        raise AnalysisError(f"The positions export lists more than {MAX_POSITIONS} securities; "
                            f"this page analyzes up to {MAX_POSITIONS}.")
    downloaded = _DOWNLOADED.search(text)
    as_of = datetime.strptime(downloaded.group(1), "%b-%d-%Y").date() if downloaded else None
    return Portfolio(tuple(sorted(found.values(), key=lambda p: p.value, reverse=True)), as_of, tuple(skipped))


def _symbol(symbol: str, description: str, is_listed: ListedCheck | None) -> str | None:
    """The export's symbol -> a SEC-style ticker; None for cash (money market "**", pending activity). Share
    classes are written without a dot (BRKB for BRK.B): rewritten only when the description names that class
    ("CLASS B" / "CL B"), the symbol as written is not a listed ticker and the dotted one is (META, "CLASS A",
    stays META)."""
    symbol = symbol.strip().upper()
    if not symbol or symbol.endswith("**") or "PENDING" in symbol:
        return None
    share_class = _CLASS.search(description.upper())
    if (share_class and is_listed is not None and len(symbol) > 1 and symbol.endswith(share_class.group(1))
            and "." not in symbol):
        dotted = f"{symbol[:-1]}.{share_class.group(1)}"
        if not is_listed(symbol) and is_listed(dotted):
            return dotted
    return symbol


def _combine(a: Position, b: Position) -> Position:
    def total(x, y):
        return None if x is None and y is None else (x or 0) + (y or 0)
    return Position(a.symbol, a.description, total(a.quantity, b.quantity), a.price or b.price,
                    a.value + b.value, total(a.cost_basis, b.cost_basis))


def _number(text: str | None) -> float | None:
    cleaned = (text or "").strip().replace("$", "").replace(",", "").replace("+", "").replace("%", "")
    if not cleaned or cleaned == "--":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None



# ---------------------------------------------------------------------------------------------- the analysis

def analyze(portfolio: Portfolio, day: date, closes: market.CloseHistory, is_fund: FundCheck | None = None,
            classify: Classify | None = None, fund_profile: FundProfiles | None = None) -> PortfolioReport:
    """Concentration and risk of `portfolio` as held on `day`, over the WINDOW_MONTHS months up to `day`."""
    total = portfolio.value
    if total <= 0:
        raise AnalysisError("The portfolio has no value to analyze.")
    securities = [p for p in portfolio.positions if not p.is_cash]
    if not securities:
        raise AnalysisError("The portfolio holds only cash: there is nothing to analyze.")
    weights = {p.symbol: p.value / total for p in securities}
    cash_weight = sum(p.value for p in portfolio.positions if p.is_cash) / total

    start = (pd.Timestamp(day) - pd.DateOffset(months=market.WINDOW_MONTHS + 1)).date() - timedelta(days=7)
    returns: dict[str, pd.Series] = {}
    excluded: list[tuple[str, str]] = []
    for symbol in weights:
        try:
            series = market.monthly_returns(closes(symbol, start, day))
        except AnalysisError as exc:
            excluded.append((symbol, str(exc)))
            continue
        if len(series) < market.MIN_MONTHS:
            excluded.append((symbol, f"{len(series)} months of prices; the backtest needs {market.MIN_MONTHS}"))
        else:
            returns[symbol] = series
    backtest, note, held, portfolio_returns, scaled, market_returns = None, "", None, None, {}, None
    try:
        if not returns:
            raise AnalysisError("No holding has enough prices for a backtest.")
        market_returns = market.monthly_returns(closes(market.MARKET, start, day))
        rf = _monthly_risk_free(closes(RISK_FREE, start, day))
        joined = pd.concat({**returns, "__market": market_returns, "__rf": rf}, axis=1, join="inner").dropna()
        joined = joined.tail(market.WINDOW_MONTHS)
        if len(joined) < market.MIN_MONTHS:
            raise AnalysisError(f"The holdings and the market share {len(joined)} months of prices; "
                                f"the backtest needs at least {market.MIN_MONTHS}.")
        priced = sum(weights[symbol] for symbol in returns)
        if priced <= 0:     # shorts offsetting the priced longs: nothing to scale up
            raise AnalysisError("The holdings with enough prices net to no long position; no backtest.")
        scaled = {symbol: weights[symbol] * sum(weights.values()) / priced for symbol in returns}
        held = joined[list(scaled)]
        portfolio_returns = held.mul(pd.Series(scaled)).sum(axis=1) + cash_weight * joined["__rf"]
        backtest = Backtest(
            portfolio_metrics=metrics("portfolio", portfolio_returns, joined["__market"], joined["__rf"]),
            market_metrics=metrics(market.MARKET, joined["__market"], joined["__market"], joined["__rf"]),
            months=len(joined), first=joined.index[0].end_time.date(),
            last=min(joined.index[-1].end_time.date(), day), risk_free=float(joined["__rf"].mean() * 12),
            excluded=tuple(excluded))
    except AnalysisError as exc:
        note = str(exc)

    variance = portfolio_returns.var() if portfolio_returns is not None else 0
    reasons = dict(excluded)
    holdings = []
    for position in portfolio.positions:
        if position.is_cash:
            holdings.append(Holding(position, position.value / total, False, None, None))
            continue
        symbol = position.symbol
        if symbol in reasons:
            beta: market.Beta | str = reasons[symbol]
        elif market_returns is None:
            beta = note
        else:
            try:
                beta = market.beta(symbol, returns[symbol], market_returns)
            except AnalysisError as exc:
                beta = str(exc)
        risk_share = (scaled[symbol] * held[symbol].cov(portfolio_returns) / variance
                      if variance and symbol in scaled else None)
        holdings.append(Holding(position, weights[symbol], _is_fund(symbol, is_fund), beta, risk_share))

    invested = sum(weights.values())
    herfindahl = sum((w / invested) ** 2 for w in weights.values())
    return PortfolioReport(
        portfolio=portfolio, holdings=tuple(holdings), cash_weight=cash_weight, herfindahl=herfindahl,
        top_five_weight=sum(sorted(weights.values(), reverse=True)[:5]),
        warnings=tuple(warnings(holdings, herfindahl)), backtest=backtest, backtest_note=note,
        breakdown=breakdown(holdings, classify, fund_profile) if classify and fund_profile else None)


def breakdown(holdings: Sequence[Holding], classify: Classify, fund_profile: FundProfiles) -> Breakdown:
    """The holdings' weights by sector, largest first, with the S&P 500's sector weights to compare."""
    stocks = [h for h in holdings if not h.position.is_cash and not h.is_fund]
    funds = [h for h in holdings if h.is_fund]
    with ThreadPoolExecutor(LOOKUP_WORKERS) as pool:
        classes = list(pool.map(lambda h: _classification(classify, h.position.symbol), stocks))
        profiles = list(pool.map(lambda h: _profile(fund_profile, h.position.symbol), funds))
        benchmark = _profile(fund_profile, market.MARKET).sectors

    by_industry: dict[str, dict[str, list[tuple[str, float]]]] = defaultdict(lambda: defaultdict(list))
    for holding, found in zip(stocks, classes):
        by_industry[found.sector or NO_SECTOR][found.industry or NO_INDUSTRY].append(
            (holding.position.symbol, holding.weight))
    through_funds: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for holding, profile in zip(funds, profiles):
        for sector, share in _fund_parts(profile):
            through_funds[sector].append((holding.position.symbol, holding.weight * share))

    sectors = [_sector(name, by_industry.get(name, {}), through_funds.get(name, []))
               for name in (by_industry.keys() | through_funds.keys()) - {CASH}]
    cash = sum(h.weight for h in holdings if h.position.is_cash)
    if cash or CASH in through_funds:
        held = (Part("Cash and money market", cash, ()),) if cash else ()
        sectors.append(_sector(CASH, {}, through_funds[CASH], held))
    return Breakdown(sectors=tuple(sorted(sectors, key=lambda s: s.weight, reverse=True)), market=benchmark,
                     stocks=sum(h.weight for h in stocks), funds=sum(h.weight for h in funds), cash=cash)


def fund_breakdown(ticker: str, summary: FundSummary, classify: Classify, fund_profile: FundProfiles) -> FundBreakdown:
    """A stock fund's sectors, largest first, each with the industries of its holdings among the fund's largest. The
    rest of a sector is one part; there is none when the filed holdings already reach Yahoo's (newer) weight."""
    profile = fund_profile(ticker)
    if not profile.sectors:
        raise AnalysisError(f"Yahoo Finance has no sector weights for {ticker.upper()}.")
    stocks = [h for h in summary.largest if h.is_common_stock and h.weight > 0]
    named = [h for h in stocks if h.ticker]
    with ThreadPoolExecutor(LOOKUP_WORKERS) as pool:
        classes = list(pool.map(lambda h: _classification(classify, h.ticker), named))
    weights = dict(_fund_parts(profile))
    by_industry: dict[str, dict[str, list[tuple[str, float]]]] = defaultdict(lambda: defaultdict(list))
    for holding, found in zip(named, classes):
        if found.sector in weights and found.industry:
            by_industry[found.sector][found.industry].append((holding.ticker, holding.weight))

    sectors = []
    for name, weight in _largest_first(list(weights.items())):
        industries = _sector(name, by_industry[name], []).industries
        rest = weight - sum(part.weight for part in industries)
        if industries and rest > ROUNDING:
            industries += (Part(OTHER_HOLDINGS, rest, ()),)
        sectors.append(Sector(name, weight, industries, ()))
    placed = sum(weight for parts in by_industry.values() for held in parts.values() for _, weight in held)
    return FundBreakdown(sectors=tuple(sectors), market=_profile(fund_profile, market.MARKET).sectors,
                         as_of=summary.holdings.report_date, largest=len(stocks),
                         largest_weight=sum(h.weight for h in stocks), placed_weight=placed)


def fund_backtest(ticker: str, day: date, closes: market.CloseHistory) -> Backtest:
    """The fund's own risk and return over the window; AnalysisError when its prices do not allow it."""
    alone = Portfolio((Position(ticker.upper(), ticker.upper(), None, None, 1.0, None),), None)
    report = analyze(alone, day, closes)
    if report.backtest is None:
        beta = report.holdings[0].beta      # why the fund itself was left out, when it was
        reason = beta if isinstance(beta, str) else report.backtest_note
        raise AnalysisError(f"No risk measures for {ticker.upper()}: {reason}")
    return report.backtest


def _classification(classify: Classify, symbol: str) -> Classification:
    try:
        return classify(symbol)
    except AnalysisError:
        return Classification(None, None)


def _profile(fund_profile: FundProfiles, symbol: str) -> FundProfile:
    try:
        return fund_profile(symbol)
    except AnalysisError:
        return FundProfile()


def _fund_parts(profile: FundProfile) -> tuple[tuple[str, float], ...]:
    """A fund as fractions of the whole: its stocks by sector, its bonds, cash and other assets, and what Yahoo leaves
    unaccounted for (all of it when Yahoo says nothing) under no sector data. Borrowed cash is negative."""
    stocks = 1.0 if profile.stock_share is None else profile.stock_share
    parts = [(sector, weight * stocks) for sector, weight in profile.sectors]
    parts += [(name, share) for name, share in ((BONDS, profile.bond_share), (CASH, profile.cash_share),
                                                (OTHER_ASSETS, profile.other_share)) if share]
    rest = 1 - sum(weight for _, weight in parts)
    return tuple((name, weight) for name, weight in (*parts, (NO_SECTOR, max(rest, 0))) if abs(weight) > ROUNDING)


def _sector(name: str, by_industry: dict[str, list[tuple[str, float]]], funds: list[tuple[str, float]],
            held: tuple[Part, ...] = ()) -> Sector:
    industries = sorted((*held, *(Part(industry, sum(w for _, w in pairs), _largest_first(pairs))
                                  for industry, pairs in by_industry.items())), key=lambda part: part.weight, reverse=True)
    weight = sum(part.weight for part in industries) + sum(w for _, w in funds)
    return Sector(name, weight, tuple(industries), _largest_first(funds))


def _largest_first(pairs: list[tuple[str, float]]) -> tuple[tuple[str, float], ...]:
    return tuple(sorted(pairs, key=lambda pair: pair[1], reverse=True))


def _monthly_risk_free(yields: pd.Series) -> pd.Series:
    """Daily T-bill yields (percent, annual) -> each month's average as a monthly rate, indexed like monthly_returns."""
    return yields.groupby(pd.DatetimeIndex(yields.index).to_period("M")).mean() / 100 / 12


def _is_fund(symbol: str, is_fund: FundCheck | None) -> bool:
    if is_fund is None:
        return False
    try:
        return is_fund(symbol)
    except AnalysisError:
        return False    # unknown: treated as a single company, so it may be warned about


def metrics(name: str, returns: pd.Series, market_returns: pd.Series, rf: pd.Series) -> Metrics:
    """Risk and return of monthly `returns` against `market_returns`, with monthly risk-free rates `rf` (aligned)."""
    excess = returns - rf
    market_excess = market_returns - rf
    beta = market.beta(name, returns, market_returns)
    raw_beta = returns.cov(market_returns) / market_returns.var()     # unrounded, for alpha and Treynor
    volatility = returns.std() * math.sqrt(12)
    excess_volatility = excess.std() * math.sqrt(12)
    downside = math.sqrt((excess.clip(upper=0) ** 2).mean()) * math.sqrt(12)
    active = returns - market_returns
    tracking_error = active.std() * math.sqrt(12)
    growth = (1 + returns).cumprod()
    peaks = pd.concat([pd.Series([1.0]), growth]).cummax().iloc[1:].to_numpy()
    annual_excess = excess.mean() * 12
    return Metrics(
        annual_return=float(growth.iloc[-1] ** (12 / len(returns)) - 1),
        volatility=float(volatility),
        sharpe=_ratio(annual_excess, excess_volatility),
        sortino=_ratio(annual_excess, downside),
        max_drawdown=float(max(0.0, (1 - growth.to_numpy() / peaks).max())),
        beta=beta,
        alpha=float(annual_excess - raw_beta * market_excess.mean() * 12),
        treynor=_ratio(annual_excess, raw_beta),
        correlation=float(returns.corr(market_returns)),
        tracking_error=float(tracking_error) if tracking_error > 1e-9 else None,
        information_ratio=_ratio(active.mean() * 12, tracking_error),
        var_95=float(max(0.0, -returns.quantile(0.05))),   # no loss in the worst 5% of months: 0
    )


def _ratio(numerator: float, denominator: float) -> float | None:
    return float(numerator / denominator) if abs(denominator) > 1e-9 else None


def warnings(holdings: list[Holding], herfindahl: float) -> list[PortfolioWarning]:
    found = []
    for holding in holdings:
        position = holding.position
        if position.is_cash or holding.is_fund:
            continue
        if holding.weight > HIGHLY_CONCENTRATED:
            found.append(PortfolioWarning("high", f"{position.symbol} is {holding.weight:.1%} of the portfolio: one company's "
                                         f"bad year is the portfolio's bad year (above {HIGHLY_CONCENTRATED:.0%})."))
        elif holding.weight > CONCENTRATED:
            found.append(PortfolioWarning("note", f"{position.symbol} is {holding.weight:.1%} of the portfolio, a concentrated "
                                         f"position (above {CONCENTRATED:.0%})."))
    effective = 1 / herfindahl if herfindahl else 0
    if effective < FEW_POSITIONS:
        funds = any(h.is_fund for h in holdings)
        found.append(PortfolioWarning("note" if funds else "high",
                             f"{effective:.1f} effective positions: most of the diversification benefit of stocks comes "
                             f"with about 15-30 of them, so most company-specific risk is still in place."
                             + (" Funds count as one position each here, though they hold many securities." if funds
                                else "")))
    riskiest = max((h for h in holdings if h.risk_share is not None), key=lambda h: h.risk_share, default=None)
    if riskiest is not None and riskiest.risk_share > RISK_DOMINANT:
        found.append(PortfolioWarning("high", f"{riskiest.position.symbol} drives {riskiest.risk_share:.0%} of the portfolio's "
                                     f"swings (its share of the variance) on {riskiest.weight:.0%} of its value."))
    return found
