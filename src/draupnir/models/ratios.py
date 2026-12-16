"""Output of the key-ratio report."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from draupnir.models.graham import WarrantAdjustment

MULTIPLE = "x"      # shown as 12.3x
PERCENT = "%"       # stored as a fraction, shown as 12.3%
PERCENT_2 = "%2"   # the same shown as 1.23%, where a tenth of a percent matters (a bank's return on assets)
USD = "$"           # per-share amount, shown as $12.34
USD_MILLIONS = "$m" # company-wide amount, stored in USD, shown as $1,234 m
NUMBER = "#"        # plain number, shown as 1.23 (beta)


@dataclass(frozen=True)
class Ratio:
    name: str
    value: float | None     # None when an input is missing or the ratio is meaningless (e.g. P/E on a loss)
    kind: str               # MULTIPLE / PERCENT / PERCENT_2 / USD / USD_MILLIONS / NUMBER
    formula: str            # how it is computed, in words
    missing: str = ""       # why `value` is None
    benchmark: str = ""     # the reference it is judged against, e.g. "at most 15x"; "" when there is none
    meets: bool | None = None   # whether `value` meets `benchmark`; None without a value or a pass/fail test
    literature: str = ""    # what the literature says about this ratio, with its source
    industry_median: float | None = None    # median of the industry peers that have a value
    industry_count: int = 0                 # how many peers that median is taken over


LOADING, READY, UNAVAILABLE = "loading", "ready", "unavailable"


@dataclass(frozen=True)
class IndustryComparison:
    """The company's industry peers and their median for each ratio."""
    state: str                          # LOADING, READY or UNAVAILABLE
    industry: str | None = None         # Yahoo Finance's industry name
    peers: tuple[str, ...] = ()         # tickers with figures, the company itself left out
    medians: Mapping[str, tuple[float, int]] = field(default_factory=dict)   # ratio name -> (median, peers)
    message: str = ""                   # what is loading, or why there is no comparison


@dataclass(frozen=True)
class PeerSet:
    """Companies another one is compared with."""
    name: str                   # what they have in common, e.g. "Large US financial companies"
    tickers: tuple[str, ...]
    outside_median: tuple[str, ...] = ()    # those shown but not counted in the peer median


@dataclass(frozen=True)
class RatioGroup:
    name: str               # e.g. "Valuation"
    ratios: tuple[Ratio, ...]


@dataclass(frozen=True)
class RatioReport:
    ticker: str
    fiscal_period: str      # latest filing the figures come from, e.g. "2026Q3"
    period_end: date
    price: float | None         # None: the ratios that need one have no value
    price_date: date | None
    groups: tuple[RatioGroup, ...]
    notes: tuple[str, ...] = ()
    standard: str = "modern"    # which benchmarks the ratios are judged against: "modern" or "graham"
    industry: IndustryComparison | None = None
    warrants: WarrantAdjustment | None = None   # Graham standard only: price-based ratios use warrants.price
