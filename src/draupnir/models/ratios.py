"""Output of the key-ratio report."""

from dataclasses import dataclass
from datetime import date

MULTIPLE = "x"      # shown as 12.3x
PERCENT = "%"       # stored as a fraction, shown as 12.3%
USD = "$"           # per-share amount, shown as $12.34


@dataclass(frozen=True)
class Ratio:
    name: str
    value: float | None     # None when an input is missing or the ratio is meaningless (e.g. P/E on a loss)
    kind: str               # MULTIPLE / PERCENT / USD
    formula: str            # how it is computed, in words
    missing: str = ""       # why `value` is None
    benchmark: str = ""     # the reference it is judged against, e.g. "at most 15x"; "" when there is none
    meets: bool | None = None   # whether `value` meets `benchmark`; None without a value or a pass/fail test
    literature: str = ""    # what the literature says about this ratio, with its source


@dataclass(frozen=True)
class RatioGroup:
    name: str               # e.g. "Valuation"
    ratios: tuple[Ratio, ...]


@dataclass(frozen=True)
class RatioReport:
    ticker: str
    fiscal_period: str      # latest filing the figures come from, e.g. "2026Q3"
    period_end: date
    price: float
    price_date: date
    groups: tuple[RatioGroup, ...]
    notes: tuple[str, ...] = ()
    standard: str = "modern"    # which benchmarks the ratios are judged against: "modern" or "graham"
