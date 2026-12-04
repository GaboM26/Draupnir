"""Output of a valuation model."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Step:
    """One displayed line of a calculation, e.g. a projected year's cash flow."""

    label: str
    value: float            # exact amount (whole USD, shares, USD per share, or a ratio)
    formula: str = ""
    unit: str = ""          # USD_MILLIONS / SHARES_MILLIONS: shown divided by a million; "" shown as is

    @property
    def shown_value(self) -> float:
        return self.value / 1_000_000 if self.unit else self.value


USD_MILLIONS = "USD m"
SHARES_MILLIONS = "shares m"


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
