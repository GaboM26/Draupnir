"""Output of the Graham stock finder: the companies found, and how far a search is."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class GrahamMatch:
    """A company graded Defensive or Enterprising."""

    ticker: str
    company_name: str
    sector: str | None
    grade: str                  # "Defensive" or "Enterprising"
    fiscal_year: int            # the year the grade is measured from
    price: float | None         # on `price_date`, adjusted for warrants as on the Graham page
    price_date: date | None
    value_name: str             # the grade's intrinsic value: "Graham Number" or "Serenity Number"
    value: float | None         # per share
    price_passes: bool | None   # whether the price meets the grade's price criteria; None when not known

    @property
    def discount(self) -> float | None:
        """How far the price is below the intrinsic value, as a share of the value; negative when above it."""
        if self.price is None or not self.value:
            return None
        return 1 - self.price / self.value


@dataclass(frozen=True)
class FinderReport:
    """A finished search."""

    finished: datetime          # UTC
    listed: int                 # companies on the exchanges searched
    rated: int                  # given the full Graham rating
    without_10k: int            # candidates that file none with figures (foreign ones), or are funds
    failed: int                 # candidates not rated because SEC or Yahoo Finance gave no answer, or a wrong one
    matches: tuple[GrahamMatch, ...]    # cheapest first: price criteria met, then by discount


@dataclass(frozen=True)
class FinderStatus:
    running: bool
    checked: int                # candidates done in the search under way
    total: int | None           # its candidates; None until they are known
    found: int
    error: str                  # why the last search gave no report; "" when it did
    report: FinderReport | None     # the last finished search, also while another one runs
