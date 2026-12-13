"""Output of the Graham rating: criteria outcomes per investor category, and the grade."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from draupnir.models.valuation import verdict


@dataclass(frozen=True)
class ListingHistory:
    """A ticker's trading record from Yahoo Finance."""

    first_trade_date: date                  # first trading day Yahoo has (its records start 1962-01-02)
    dividends_by_year: dict[int, float]     # calendar year -> dividends per share; every year on record

    @property
    def records_start_before_listing(self) -> bool:
        """True when the first date is just where Yahoo's records begin, not the listing date."""
        return self.first_trade_date <= YAHOO_RECORDS_START


YAHOO_RECORDS_START = date(1962, 1, 2)


class Outcome(Enum):
    PASS = "Pass"
    FAIL = "Fail"
    UNKNOWN = "Not enough data"
    NOT_APPLICABLE = "Not applicable"   # the test's inputs do not exist for this company


def combine(outcomes: list[Outcome]) -> Outcome:
    """All must pass: any failure fails; otherwise any unknown leaves the result unknown.

    Choice: a criterion that does not apply also leaves the result unknown, so a company is never
    graded Defensive or Enterprising on fewer tests than Graham set.
    """
    if Outcome.FAIL in outcomes:
        return Outcome.FAIL
    if Outcome.UNKNOWN in outcomes or Outcome.NOT_APPLICABLE in outcomes:
        return Outcome.UNKNOWN
    return Outcome.PASS


@dataclass(frozen=True)
class Criterion:
    number: str     # Graham's numbering, e.g. "2-A"
    rule: str       # the rule, in words
    benchmark: str  # the threshold, with this company's figures filled in where it depends on them
    observed: str   # what the company's data shows
    outcome: Outcome


@dataclass(frozen=True)
class GrahamCategory:
    """One investor category (Defensive or Enterprising)."""

    name: str
    quality: tuple[Criterion, ...]          # decide the grade
    price: tuple[Criterion, ...]            # is the stock cheap enough today
    intrinsic_value_name: str               # "Graham Number" / "Serenity Number"
    intrinsic_value: float | None           # per share; None when it cannot be computed
    intrinsic_value_formula: str
    current_price: float | None

    @property
    def quality_outcome(self) -> Outcome:
        return combine([c.outcome for c in self.quality])

    @property
    def price_outcome(self) -> Outcome:
        return combine([c.outcome for c in self.price])

    @property
    def verdict(self) -> str | None:
        """Today's price against the intrinsic value ("Undervalued by 7.23%."), as the valuation models
        say it; None without both."""
        if self.intrinsic_value is None or not self.current_price:
            return None
        return verdict(self.intrinsic_value, self.current_price)


@dataclass(frozen=True)
class GrowthValue:
    """Graham's growth-stock formula (The Intelligent Investor, ch. 11) with his 1974 interest-rate
    adjustment:

        value = EPS x (8.5 + 2g) x 4.4 / Y

    8.5 is the P/E of a company with no growth, g the annual growth rate in percent, 4.4 the Aaa
    corporate bond yield (percent) when Graham set the formula, Y today's Aaa yield (percent).
    """

    value: float | None     # per share; None when it cannot be computed
    formula: str            # the formula with this company's figures, or why there is no value
    growth: str             # how g was measured, or "" when it was not
    current_price: float | None

    @property
    def verdict(self) -> str | None:
        if self.value is None or not self.current_price:
            return None
        return verdict(self.value, self.current_price)


@dataclass(frozen=True)
class MarginOfSafety:
    """Graham's margin of safety (The Intelligent Investor, ch. 20): the earning power on the price paid
    above the going rate for bonds.

        earnings yield = earning power (by default average EPS over up to ten years) / price
        margin a year  = earnings yield - Moody's Aaa corporate bond yield
        over ten years = 10 x the margin a year, as a share of the price paid

    His example: earning power of 9% on the price against a 4% bond rate leaves 5% a year, about 50% of
    the price over ten years, "sufficient to provide a very real margin of safety".
    """

    earning_power: float | None     # EPS per share; None when it cannot be measured
    basis_text: str                 # what it is, e.g. "average EPS, FY2016-FY2025 (10 years)"
    price: float | None
    bond_yield: float | None        # fraction (0.05 = 5%)
    bond_date: date | None
    reason: str = ""                # why there is no margin; "" when there is one
    basis: str = "past10"           # services.graham.EARNING_POWER_WINDOWS: past10 or past5

    TARGET_MARGIN = 0.05            # not a field: Graham's example, 5 points a year (about 50% over ten years)

    @property
    def earnings_yield(self) -> float | None:
        if self.earning_power is None or not self.price:
            return None
        return self.earning_power / self.price

    @property
    def margin(self) -> float | None:
        """Earnings yield minus the bond yield, a year; negative when bonds earn more."""
        if self.earnings_yield is None or self.bond_yield is None:
            return None
        return self.earnings_yield - self.bond_yield

    @property
    def ten_year_margin(self) -> float | None:
        return None if self.margin is None else 10 * self.margin

    @property
    def target_price(self) -> float | None:
        """The highest price that still leaves Graham's margin a year (TARGET_MARGIN):
        earning power / (bond yield + TARGET_MARGIN). None without positive earning power or a bond yield."""
        if self.earning_power is None or self.earning_power <= 0 or self.bond_yield is None:
            return None
        return self.earning_power / (self.bond_yield + self.TARGET_MARGIN)

    @property
    def target_pe(self) -> float | None:
        """The P/E on earning power at the target price: 1 / (bond yield + TARGET_MARGIN)."""
        target = self.target_price
        return None if target is None else target / self.earning_power

    @property
    def target_margin(self) -> float:
        return self.TARGET_MARGIN

    @property
    def target_gap(self) -> float | None:
        """How far the price is below the target price, as a share of the target (negative: above it)."""
        if self.target_price is None or not self.price:
            return None
        return 1 - self.price / self.target_price


@dataclass(frozen=True)
class WarrantAdjustment:
    """Graham's price adjustment for outstanding warrants (The Intelligent Investor, ch. 16): warrants
    are part of what the market pays for the common equity, so their market value is added to it.

        adjusted price = quoted price + market value of all warrants / common shares outstanding
    """

    warrants: float             # outstanding at `as_of`
    as_of: date                 # balance-sheet date the count comes from
    shares: float | None        # common shares outstanding at `as_of`
    value: float | None         # all warrants together, USD; None when no value was found
    source: str                 # where `value` comes from, or why there is none
    quoted_price: float

    @property
    def per_share(self) -> float | None:
        if self.value is None or not self.shares:
            return None
        return self.value / self.shares

    @property
    def adjusted_price(self) -> float | None:
        """None when the warrants could not be valued: the quoted price stands."""
        return None if self.per_share is None else self.quoted_price + self.per_share

    @property
    def price(self) -> float:
        """The price to judge the stock at."""
        return self.quoted_price if self.adjusted_price is None else self.adjusted_price


@dataclass(frozen=True)
class GrahamRating:
    ticker: str
    company_name: str
    fiscal_year: int                # latest fiscal year loaded; criteria are measured from it
    years_loaded: tuple[int, ...]   # fiscal years with annual figures, oldest first
    price_date: date | None
    current_price: float | None     # quoted; the price criteria use warrants.price when there are warrants
    defensive: GrahamCategory
    enterprising: GrahamCategory
    growth_value: GrowthValue
    notes: tuple[str, ...]
    listing: ListingHistory | None = None   # None when Yahoo had no record
    warrants: WarrantAdjustment | None = None   # None when the latest balance sheet shows no warrants
    margin_of_safety: MarginOfSafety | None = None

    @property
    def target_quoted_price(self) -> float | None:
        """With warrants valued, the quoted price that leaves Graham's margin: the target price less the warrants per
        share. None without warrants valued, without a target, or when the warrants alone are worth more."""
        target = self.margin_of_safety.target_price if self.margin_of_safety else None
        if target is None or self.warrants is None or self.warrants.per_share is None:
            return None
        return target - self.warrants.per_share if target > self.warrants.per_share else None

    @property
    def grade(self) -> str:
        """GrahamValue's ladder (without its NCAV grade): the best category whose quality criteria
        all pass. "Undetermined" when nothing passes yet but missing data could still change that."""
        defensive, enterprising = self.defensive.quality_outcome, self.enterprising.quality_outcome
        if defensive is Outcome.PASS:
            return "Defensive"
        if enterprising is Outcome.PASS:
            return "Enterprising"
        if Outcome.UNKNOWN in (defensive, enterprising):
            return "Undetermined"
        return "Ungraded"
