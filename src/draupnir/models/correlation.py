"""Output of the correlation of two securities."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class MonthReturns:
    """Both securities' total returns in one month, as fractions."""

    month: date             # the month's last day; the last month may be partial and ends on the day asked for
    ticker: float
    other: float


@dataclass(frozen=True)
class Correlation:
    ticker: str             # lower case, as the pages take it
    other: str
    coefficient: float      # Pearson's, -1 to 1
    returns: tuple[MonthReturns, ...]       # what it was computed from, oldest month first

    @property
    def months(self) -> int:
        return len(self.returns)

    @property
    def first(self) -> date:
        return self.returns[0].month

    @property
    def last(self) -> date:
        return self.returns[-1].month
