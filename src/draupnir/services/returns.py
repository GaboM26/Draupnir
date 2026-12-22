"""The yearly return of buying at a price and receiving a stream of yearly cash: Excel's RATE, by bisection (pure)."""

from collections.abc import Sequence

LOWEST, HIGHEST = -0.99, 1.0      # rates searched: a loss of 99% a year to a gain of 100%
TOLERANCE = 1e-7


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
