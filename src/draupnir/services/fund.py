"""Funds (ETFs): a fund's holdings summarized. Pure: receives the parsed N-PORT schedule."""

from collections import defaultdict

from draupnir.models.fund import FundHoldings, FundSummary, asset_category_name

LARGEST = 25


def summarize(holdings: FundHoldings, largest: int = LARGEST) -> FundSummary:
    """Largest positions by value, weight of the ten largest, and the mix by asset type and country
    (fractions of net assets; derivatives count at their reported value, often their unrealized gain)."""
    by_weight = sorted(holdings.holdings, key=lambda h: h.weight, reverse=True)
    return FundSummary(
        holdings=holdings,
        count=len(holdings.holdings),
        top_ten_weight=sum(h.weight for h in by_weight[:10]),
        largest=tuple(by_weight[:largest]),
        asset_mix=_mix((asset_category_name(h.asset_category), h.weight) for h in holdings.holdings),
        countries=_mix((h.country or "Unknown", h.weight) for h in holdings.holdings),
    )


def _mix(pairs) -> tuple[tuple[str, float], ...]:
    totals: dict[str, float] = defaultdict(float)
    for key, weight in pairs:
        totals[key] += weight
    return tuple(sorted(totals.items(), key=lambda item: item[1], reverse=True))
