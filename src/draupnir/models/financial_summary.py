"""A company's financial summary in the layout of The Intelligent Investor's chapter 18 tables."""

from dataclasses import dataclass
from datetime import date

# How a figure is shown.
PRICE = "price"         # dollars and cents: price, book value per share, EPS, dividend rate
USD = "usd"             # whole dollars: market value, debt, sales, net income
COUNT = "count"         # number of shares
YEAR = "year"           # "Dividends since"
MULTIPLE = "multiple"   # 16.5x
PERCENT = "percent"     # 6.2%
GROWTH = "growth"       # +59%; a fall shows as "decrease"

FIGURES, RATIOS, GROWTH_SECTION = "", "Ratios", "Growth in per-share earnings"
CONSENSUS_SECTION = "Analysts' consensus (Yahoo Finance)"


@dataclass(frozen=True)
class Figure:
    key: str                # the row, the same for every company
    label: str
    value: float | None
    kind: str
    section: str = FIGURES
    note: str = ""          # shown beside the value (e.g. "FY2025"), or why it is missing


@dataclass(frozen=True)
class FinancialSummary:
    ticker: str
    company_name: str
    fiscal_year: int        # the 10-K the figures come from
    price_date: date
    figures: tuple[Figure, ...]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comparison:
    """Companies set side by side: their summaries in column order, why each compared company is there
    ("closest in size to KO in Beverages" / "chosen for comparison"), and the companies left out, why."""
    summaries: tuple[FinancialSummary, ...]
    related_to: dict[str, str]
    errors: tuple[str, ...]
