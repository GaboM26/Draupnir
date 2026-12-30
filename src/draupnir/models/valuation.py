"""Output of a valuation model."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Step:
    """One displayed line of a calculation, e.g. a projected year's cash flow."""

    label: str
    value: float            # exact amount (whole USD, shares, USD per share, or a ratio)
    formula: str = ""
    unit: str = ""          # USD_MILLIONS / SHARES_MILLIONS: shown divided by a million; PERCENT: a
                            # fraction shown x 100; "" shown as is
    key: str = ""           # set on the inputs a value rests on, listed beside it: the parameter's name when the step
                            # is one ("discount"), else a name of its own ("return_on_equity")
    fallback: bool = False  # a general figure, used because the company's own could not be worked out; not on
                            # a WACC, whose weights are the company's own even where a rate in it is assumed (a warning says so)

    @property
    def in_millions(self) -> bool:
        return self.unit in (USD_MILLIONS, SHARES_MILLIONS)

    @property
    def shown_value(self) -> float:
        if self.in_millions:
            return self.value / 1_000_000
        return self.value * 100 if self.unit == PERCENT else self.value


@dataclass(frozen=True)
class EpsConsensus:
    """Analysts' average EPS estimates for a company (Yahoo Finance). Analysts count EPS on their own
    "normalized" basis (one-off items left out), so only ratios between these figures are used."""

    last_year_eps: float                    # the last reported fiscal year, on the analysts' basis
    next_year_eps: float                    # estimate for the fiscal year after the current one
    analysts: int
    long_term_growth: float | None = None   # expected annual EPS growth over five years, when given
    this_year_eps: float | None = None      # estimate for the current fiscal year, when given


@dataclass(frozen=True)
class Beta:
    """How a stock's monthly total returns moved with the market's (services/market.py)."""

    raw: float          # covariance(stock, market) / variance(market)
    adjusted: float     # Blume / Bloomberg: 2/3 raw + 1/3 (betas drift toward 1)
    months: int         # monthly returns used
    first: date         # first and last month-end of the window
    last: date
    market: str         # the market's symbol, e.g. "SPY"


@dataclass(frozen=True)
class CapmInputs:
    """What the CAPM cost of equity needs besides the equity risk premium, as of `day`."""

    beta: Beta
    risk_free: float    # 10-year US Treasury yield, as a fraction
    day: date


USD_MILLIONS = "USD m"
SHARES_MILLIONS = "shares m"
PERCENT = "%"


@dataclass(frozen=True)
class Scenario:
    """One exit multiple of a model that ends on a sale (Buffettology): what it sells for, the most to pay for the
    model's required return, and the yearly return at the period-end price."""

    label: str                      # e.g. "Median past P/E (14.2)"
    exit_price: float               # per share, at the end of the horizon
    value: float                    # per share today, at the required return
    period_return: float | None     # yearly return at the period-end price; None when not solvable


@dataclass(frozen=True)
class Caution:
    """Something that makes a value less reliable: an assumed input, a limit reached, a value resting on one part."""

    title: str      # a few words, to be scanned: "Growth held to 20%"
    text: str       # the whole of it, understandable without the title


@dataclass(frozen=True)
class Projection:
    """What a model projects, per share, reduced to the one shape all three share: an amount that grows, is paid out in
    part along the way and is worth a multiple at the end. From it services/returns.growth_needed works out the growth
    a price assumes."""

    what: str                   # "EPS" or "free cash flow"
    start: float                # the amount per share before any growth, more than zero
    start_from: str             # that amount in words, beside the latest actual one when it differs
    years: int                  # how many years are projected
    growth_years: int           # how many of them grow it (one fewer when the first year is the start itself)
    discount: float
    paid_out: float             # the share of each year's amount that counts as cash
    exit_multiple: float        # the end's worth / the last year's amount
    after: str                  # the end, in words: "a sale at 14.5 times earnings"
    extra: float = 0.0          # worth beside the projection (the DCF's cash less debt)
    past_eps_growth: float | None = None    # yearly, from 10-K EPS over ten fiscal years (services/eps.py)


@dataclass(frozen=True)
class ValuationResult:
    model: str
    ticker: str
    fiscal_period: str
    price_date: date
    current_price: float
    intrinsic_value: float
    """Estimated value per share."""
    steps: tuple[Step, ...] = ()
    warnings: tuple[Caution, ...] = ()
    dividends: tuple[float, ...] = ()
    """Projected dividends per share, year 1 first (models that end on a sale; with `scenarios`)."""
    scenarios: tuple[Scenario, ...] = ()
    """The sale at each exit multiple; `intrinsic_value` is the headline one's value."""
    projection: Projection | None = None
    """None when nothing positive is projected, or nothing grows (a one-year horizon)."""

    @property
    def upside(self) -> float | None:
        """Fractional difference of intrinsic value over current price (0.25 = 25% undervalued); None at a zero price."""
        return self.intrinsic_value / self.current_price - 1 if self.current_price else None

    @property
    def verdict(self) -> str:
        return verdict(self.intrinsic_value, self.current_price)


def verdict(value: float, price: float) -> str:
    """Over/under-valued summary: undervaluation is measured relative to the price,
    overvaluation relative to the intrinsic value."""
    if not value or not price:
        return "No verdict: the estimated value or the price is zero."
    if value > price:
        return f"Undervalued by {abs((value / price - 1) * 100):.2f}%."
    if value < price:
        return f"Overvalued by {abs((price / value - 1) * 100):.2f}%."
    return "Priced at its estimated intrinsic value."
