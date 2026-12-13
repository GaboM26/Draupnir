"""A bond fund's debt holdings summarized: yield to maturity, duration, maturities, issuers. Pure.

Each bond is priced from its N-PORT line (value / principal) and treated as held to its stated maturity,
paying its coupon twice a year (the US convention):

  price            P + accrued = sum over coupon dates t of (c/2) / (1 + y/2)^(2t)  +  1 / (1 + y/2)^(2T)
                   per 1 of principal; c = coupon rate, T = years to maturity, coupon dates T, T - 0.5, ... > 0;
                   P is the reported (clean) price, accrued = c/2 x the part of the current half year gone by
  yield to maturity  the y that solves it (bisection)
  modified duration  (sum of t x present value of each payment) / (P + accrued) / (1 + y/2): the % price
                   change for a 1-point change in yield
  fund duration    |DV01| x 10,000 / net assets when the fund reports its DV01 (its own measure, calls and
                   derivatives included; filers differ on its sign); else the value-weighted modified duration
                   of the priced bonds

Mortgage- and asset-backed pools are left out of the yield and the computed duration: they repay principal along
the way (so their final maturity overstates their life) and some filers report their original principal, not
what is left (BND's pools priced that way yield 8-10%). A bond whose yield falls outside YIELD_RANGE is left out
too: above it, priced near default (often close to maturity), its yield is not what it will pay; below it, days
from maturity or filed with its accrued interest, the yield is price noise. A few such lines would pull the fund's
yield up or down. Fund figures are value-weighted.
Bogle's expected return for a bond fund is its starting yield less its costs (`expected_return`); none when Yahoo
gives no expense ratio.
"""

from datetime import date

from draupnir.models.fund import ISSUER_CATEGORIES, BondSummary, FundHoldings, Holding
from draupnir.services.fund import mix

MATURITY_BUCKETS = ((1, "Under 1 year"), (3, "1-3 years"), (5, "3-5 years"), (10, "5-10 years"),
                    (20, "10-20 years"), (float("inf"), "20 years or more"))
PRICE_RANGE = (0.05, 2.0)   # per 1 of principal; outside it the line is not a plain bond position (or misfiled).
                            # The floor admits a 30-year zero-coupon bond up to a ~10% yield.
YIELD_RANGE = (-0.05, 0.5)  # outside it the yield is price noise (days from maturity, value filed with accrued
                            # interest) or a distressed bond's, not the fund's: left out of the yield and duration


def summarize(holdings: FundHoldings) -> BondSummary:
    debt = [h for h in holdings.holdings if h.is_debt]
    dated = [(h, _years(holdings.report_date, h.maturity)) for h in debt if h.maturity is not None]
    dated = [(h, years) for h, years in dated if years > 0]
    priced = []
    for h, years in dated:
        if not h.is_pooled_debt and h.units == "PA" and h.balance > 0 and h.coupon is not None and h.value_usd > 0:
            price = h.value_usd / h.balance
            if PRICE_RANGE[0] <= price <= PRICE_RANGE[1]:
                y = yield_to_maturity(price, h.coupon, years)
                if YIELD_RANGE[0] <= y <= YIELD_RANGE[1]:
                    priced.append((h.value_usd, y, modified_duration(h.coupon, years, y)))
    priced_value = sum(value for value, _, _ in priced)
    if holdings.dv01 and holdings.net_assets > 0:
        duration, source = abs(holdings.dv01) * 10_000 / holdings.net_assets, "fund"
    elif priced_value:
        duration, source = sum(value * d for value, _, d in priced) / priced_value, "holdings"
    else:
        duration, source = None, None
    return BondSummary(
        debt_weight=sum(h.weight for h in debt),
        yield_to_maturity=sum(value * y for value, y, _ in priced) / priced_value if priced_value else None,
        priced_weight=priced_value / holdings.net_assets if holdings.net_assets > 0 else 0.0,
        average_coupon=_weighted([(h.value_usd, h.coupon) for h in debt if h.coupon is not None
                                  and (h.maturity is None or h.maturity > holdings.report_date)]),   # matured left out, as below
        average_maturity=_weighted([(h.value_usd, years) for h, years in dated]),
        duration=duration,
        duration_source=source,
        maturities=_buckets(dated),
        issuers=mix((ISSUER_CATEGORIES.get(h.issuer_category or "", h.issuer_category or "Unknown"), h.weight)
                    for h in debt),
        in_default=sum(h.weight for h in debt if h.in_default),
    )


def expected_return(summary: BondSummary, expense_ratio: float | None) -> float | None:
    """Bogle's expected return for bonds: the starting yield, less the fund's costs. None when either is unknown."""
    if summary.yield_to_maturity is None or expense_ratio is None:
        return None
    return summary.yield_to_maturity - expense_ratio


def yield_to_maturity(price: float, coupon: float, years: float) -> float:
    """The yield (annual, compounded twice a year) at which a bond's payments are worth `price` (clean, per 1 of
    principal) plus the interest accrued since the last coupon date."""
    next_coupon = years % 0.5 or 0.5
    price += coupon / 2 * (1 - next_coupon / 0.5)
    low, high = -0.5, 2.0       # price falls as yield rises: bisect
    for _ in range(100):
        middle = (low + high) / 2
        if _price(coupon, years, middle) > price:
            low = middle
        else:
            high = middle
    return round((low + high) / 2, 6)


def modified_duration(coupon: float, years: float, y: float) -> float:
    payments = _payments(coupon, years)
    values = [(t, amount / (1 + y / 2) ** (2 * t)) for t, amount in payments]
    price = sum(value for _, value in values)
    return sum(t * value for t, value in values) / price / (1 + y / 2)


def _price(coupon: float, years: float, y: float) -> float:
    return sum(amount / (1 + y / 2) ** (2 * t) for t, amount in _payments(coupon, years))


def _payments(coupon: float, years: float) -> list[tuple[float, float]]:
    """(years from now, amount per 1 of principal): coupons every half year back from maturity, principal at maturity."""
    payments, t = [], years
    while t > 0:
        payments.append((t, coupon / 2))
        t -= 0.5
    payments[0] = (years, coupon / 2 + 1.0)
    return payments


def _years(start: date, end: date) -> float:
    return (end - start).days / 365.25


def _weighted(pairs: list[tuple[float, float]]) -> float | None:
    total = sum(weight for weight, _ in pairs if weight > 0)
    return sum(weight * value for weight, value in pairs if weight > 0) / total if total else None


def _buckets(dated: list[tuple[Holding, float]]) -> tuple[tuple[str, float], ...]:
    totals = dict(mix((next(name for limit, name in MATURITY_BUCKETS if years < limit), h.weight) for h, years in dated))
    return tuple((name, totals[name]) for _, name in MATURITY_BUCKETS if name in totals)
