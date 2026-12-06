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


USD_MILLIONS = "USD m"
SHARES_MILLIONS = "shares m"
PERCENT = "%"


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

    @property
    def upside(self) -> float:
        """Fractional difference of intrinsic value over current price (0.25 = 25% undervalued)."""
        return self.intrinsic_value / self.current_price - 1

    @property
    def verdict(self) -> str:
        return verdict(self.intrinsic_value, self.current_price)


def verdict(value: float, price: float) -> str:
    """Over/under-valued summary: undervaluation is measured relative to the price,
    overvaluation relative to the intrinsic value."""
    if value > price:
        return f"Undervalued by {abs((value / price - 1) * 100):.2f}%."
    if value < price:
        return f"Overvalued by {abs((price / value - 1) * 100):.2f}%."
    return "Priced at its estimated intrinsic value."
