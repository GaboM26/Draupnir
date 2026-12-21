"""Funds (ETFs): a fund's holdings summarized. Pure: receives the parsed N-PORT schedule."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace

from draupnir.models.fund import BOND_FUND, OTHER_FUND, STOCK_FUND, FundHoldings, FundSummary, Holding, asset_category_name

LARGEST = 25

# (kind, value) identifiers, kind "cusip" or "isin" -> a ticker for each, in order (None where unknown)
TickerLookup = Callable[[list[tuple[str, str]]], list[str | None]]


def summarize(holdings: FundHoldings, largest: int = LARGEST) -> FundSummary:
    """Largest positions by value, weight of the ten largest, and the mix by asset type and country
    (fractions of net assets; derivatives count at their reported value, often their unrealized gain)."""
    by_weight = sorted(holdings.holdings, key=lambda h: h.weight, reverse=True)
    return FundSummary(
        holdings=holdings,
        count=len(holdings.holdings),
        top_ten_weight=sum(h.weight for h in by_weight[:10]),
        largest=tuple(by_weight[:largest]),
        asset_mix=mix((asset_category_name(h.asset_category), h.weight) for h in holdings.holdings),
        countries=mix((h.country or "Unknown", h.weight) for h in holdings.holdings),
    )


UNSUPPORTED_CATEGORIES = ("commodit", "digital asset", "trading--", "allocation")   # Morningstar categories, lowercase
MAJORITY = 0.5


def kind(holdings: FundHoldings | None, category: str | None) -> str:
    """STOCK_FUND or BOND_FUND when common stock or debt is most of the fund's net assets; OTHER_FUND for the rest:
    no N-PORT holdings (commodity and crypto trusts), a commodity, digital-asset, leveraged/inverse
    ("Trading--") or allocation category (Yahoo's, Morningstar's names), or neither a stock nor a debt majority."""
    if holdings is None or (category and any(word in category.lower() for word in UNSUPPORTED_CATEGORIES)):
        return OTHER_FUND
    if sum(h.weight for h in holdings.holdings if h.is_common_stock) >= MAJORITY:
        return STOCK_FUND
    # Without a category, a commodity futures fund (PDBC: mostly T-bills held as collateral) counts as a bond fund.
    if sum(h.weight for h in holdings.holdings if h.is_debt) >= MAJORITY:
        return BOND_FUND
    return OTHER_FUND


def with_tickers(holdings: FundHoldings, lookup: TickerLookup, largest: int = LARGEST) -> FundHoldings:
    """`holdings` with tickers filled in for the largest positions whose filer gave none. Only the positions the
    fund page and card list are looked up; the rest keep what was filed."""
    wanted = [h for h in sorted(holdings.holdings, key=lambda h: h.weight, reverse=True)[:largest]
              if h.ticker is None and (h.cusip or h.isin)]
    if not wanted:
        return holdings
    found = dict(zip((id(h) for h in wanted),
                     lookup([_identifier(h) for h in wanted])))
    return replace(holdings, holdings=tuple(replace(h, ticker=found[id(h)]) if found.get(id(h)) else h
                                            for h in holdings.holdings))


def _identifier(holding: Holding) -> tuple[str, str]:
    """What to look a holding up by: its CUSIP, else its ISIN. A CUSIP that starts with a letter is a foreign
    security's CINS, which OpenFIGI does not find as a CUSIP (UBS): its ISIN when there is one."""
    if holding.isin and not (holding.cusip and holding.cusip[0].isdigit()):
        return "isin", holding.isin
    return "cusip", holding.cusip


def mix(pairs) -> tuple[tuple[str, float], ...]:
    """(key, weight) pairs -> total weight per key, largest first."""
    totals: dict[str, float] = defaultdict(float)
    for key, weight in pairs:
        totals[key] += weight
    return tuple(sorted(totals.items(), key=lambda item: item[1], reverse=True))
