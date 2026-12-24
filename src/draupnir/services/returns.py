"""The yearly return of buying at a price and receiving a stream of yearly cash (Excel's RATE), and the growth a price
assumes: both by bisection (pure)."""

from collections.abc import Sequence

from draupnir.models.valuation import Projection

LOWEST, HIGHEST = -0.99, 1.0      # rates searched: a loss of 99% a year to a gain of 100%
TOLERANCE = 1e-7
LOWEST_GROWTH, HIGHEST_GROWTH = -0.50, 1.0    # growth rates searched


def present_value(cash: Sequence[float], rate: float) -> float:
    """cash[0] at the end of year 1, cash[1] at the end of year 2, ..., discounted at `rate`."""
    return sum(amount / (1 + rate) ** year for year, amount in enumerate(cash, start=1))


def annual_return(price: float, cash: Sequence[float]) -> float | None:
    """The yearly rate at which `cash` (every amount zero or more, year 1 first) is worth `price` today, to 0.01%;
    None when the price is not positive, there is no cash, or the rate is outside -99%..100%. With cash of zero or
    more, the present value falls as the rate rises, so there is one answer at most."""
    if price <= 0 or not any(cash):
        return None
    low, high = LOWEST, HIGHEST
    if present_value(cash, high) > price or present_value(cash, low) < price:
        return None
    while high - low > TOLERANCE:
        middle = (low + high) / 2
        if present_value(cash, middle) > price:
            low = middle
        else:
            high = middle
    return round((low + high) / 2, 4)


def return_with_sale(price: float, dividends: Sequence[float], sale: float) -> float | None:
    """The yearly return of paying `price` for `dividends` (year 1 first) and selling for `sale` with the last one."""
    if not dividends:
        return None
    return annual_return(price, [*dividends[:-1], dividends[-1] + sale])


def projected_value(projection: Projection, growth: float) -> float:
    """What the projection is worth per share today when its amount grows `growth` every year instead."""
    first = projection.years - projection.growth_years      # 1 when year 1 is the start itself, else 0
    amounts = [projection.start * (1 + growth) ** (year - first) for year in range(1, projection.years + 1)]
    cash = [amount * projection.paid_out for amount in amounts]
    cash[-1] += amounts[-1] * projection.exit_multiple
    return projection.extra + present_value(cash, projection.discount)


def growth_needed(price: float, projection: Projection | None) -> float | None:
    """The steady yearly growth at which the projection is worth `price`, to 0.01%: what the price assumes. None
    without a projection, or when no rate from -50% to 100% gives it. A higher rate is always worth more."""
    if projection is None or price <= 0:
        return None
    low, high = LOWEST_GROWTH, HIGHEST_GROWTH
    if projected_value(projection, low) > price or projected_value(projection, high) < price:
        return None
    while high - low > TOLERANCE:
        middle = (low + high) / 2
        if projected_value(projection, middle) < price:
            low = middle
        else:
            high = middle
    return round((low + high) / 2, 4) + 0.0     # never -0.0, which prints as "-0.00%"


def assumed_growth(price: float, value: float, projection: Projection | None) -> dict[str, float | None] | None:
    """The yearly growth `price` needs, the steady growth that gives the model's own `value` and past EPS growth, each
    None when there is none; None without a projection. `price_assumes` says the same in words."""
    if projection is None or price <= 0:
        return None
    return {"needed": growth_needed(price, projection), "own": growth_needed(value, projection),
            "past": projection.past_eps_growth}


def price_assumes(price: float, value: float, projection: Projection | None) -> str | None:
    """What growth `price` assumes, in words, beside the steady growth that gives the model's own `value` (so the two
    always compare the way price and value do) and past EPS growth. None without a projection."""
    growth = assumed_growth(price, value, projection)
    if growth is None:
        return None
    needed, own, past = growth["needed"], growth["own"], growth["past"]
    path = f"for {projection.growth_years} year{'s' if projection.growth_years > 1 else ''} from {projection.start_from}, then {projection.after}"
    if needed is None:
        cheap = projected_value(projection, LOWEST_GROWTH) > price
        text = (f"Even with {projection.what} {'shrinking 50%' if cheap else 'doubling'} every year {path}, it would be worth "
                f"{'more' if cheap else 'less'} than ${price:,.2f} at a discount rate of {projection.discount:.2%}.")
    else:
        text = (f"For ${price:,.2f} to be fair at a discount rate of {projection.discount:.2%}, {projection.what} "
                f"{'has to grow' if needed >= 0 else 'could shrink'} {abs(needed):.2%} a year {path}.")
    if own is not None:
        text += f" This model's own value equals steady growth of {own:.2%} a year."
    if past is not None:
        text += f" Past EPS growth was {past:.2%} a year (10-K three-year medians, seven years apart)."
    return text
