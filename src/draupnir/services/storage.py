"""Company and fund data held in memory. Nothing is written to disk.

A company (or a fund's holdings) is fetched (from SEC, through the `fetch` callable the CLI wires in)
the first time it is asked for, kept while it is fresh, and fetched again once it is older than
`max_age`. At most `max_entries` are kept; the least recently used one is dropped first.
"""

import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Generic, TypeVar

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period

log = logging.getLogger(__name__)

T = TypeVar("T")

FetchCompany = Callable[[str], tuple[dict, pd.DataFrame]]
"""ticker -> (company row, statement rows); AnalysisError for a ticker SEC does not list."""


@dataclass(frozen=True)
class CompanyData:
    company: dict               # company row (models/company.py keys)
    financials: pd.DataFrame    # statement rows (models/financial.py columns)
    fetched: datetime           # UTC

    @property
    def latest_period(self) -> str | None:
        """Fiscal period of the latest 10-K/10-Q, e.g. '2026Q3' (a fiscal year counts as Q4)."""
        fy, fp = self.company.get("fy"), self.company.get("fp")
        if fy is None or fp is None:
            return None
        return f"{fy}{'Q4' if fp == 'FY' else fp}"

    @property
    def latest_year(self) -> str | None:
        """Fiscal year of the latest 10-K, e.g. '2025' while 2026's 10-Qs come in."""
        fy, fp = self.company.get("fy"), self.company.get("fp")
        if fy is None or fp is None:
            return None
        return str(int(fy) if fp == "FY" else int(fy) - 1)


class Store(Generic[T]):
    """Values fetched on demand by key and held in memory: fetched the first time a key is asked for,
    kept while fresh, fetched again once older than `max_age`; at most `max_entries`, the least recently
    used dropped first. If a refresh fails but an older copy is held, the older copy is returned and the
    failure logged."""

    def __init__(self, fetch: Callable[[str], T], max_entries: int = 32, max_age: timedelta = timedelta(hours=12),
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._fetch = fetch
        self._max_entries = max_entries
        self._max_age = max_age
        self._now = now
        self._entries: OrderedDict[str, tuple[T, datetime]] = OrderedDict()
        self._lock = threading.Lock()   # the web UI serves requests on several threads

    def _load(self, key: str) -> T:
        return self._fetch(key)

    def get(self, key: str) -> T:
        """The value for `key`, fetched when missing or out of date."""
        with self._lock:
            entry = self._entries.get(key)
        if entry is None or self._now() - entry[1] > self._max_age:
            try:
                entry = (self._load(key), self._now())
            except Exception:
                if entry is None:
                    raise
                log.exception("refreshing %s failed; using data fetched %s", key, entry[1])
        with self._lock:
            self._entries[key] = entry
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return entry[0]


class CompanyStore(Store[CompanyData]):
    """Companies by ticker, fetched from SEC through `fetch` (ticker -> company row, statement rows)."""

    def __init__(self, fetch: FetchCompany, max_companies: int = 32, max_age: timedelta = timedelta(hours=12),
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        super().__init__(fetch, max_companies, max_age, now)

    def _load(self, key: str) -> CompanyData:
        company, financials = self._fetch(key)
        return CompanyData(company, financials, self._now())


PERIODS_SHOWN = 5
_YEAR = re.compile(r"^\d{4}$")


def statement_periods(start: str, annual: bool) -> list[tuple[str, str]]:
    """(fiscal year, "FY" or "Q1".."Q4") of the PERIODS_SHOWN periods from `start` ('2025' or '2025Q3') back, newest first."""
    if annual:
        if not _YEAR.match(start):
            raise AnalysisError(f"Fiscal year must look like 2025, got {start!r}.")
        return [(str(int(start) - back), "FY") for back in range(PERIODS_SHOWN)]
    fiscal_year, fiscal_quarter = split_fiscal_period(start)
    year, quarter = int(fiscal_year), int(fiscal_quarter[1])
    periods = []
    for _ in range(PERIODS_SHOWN):
        periods.append((str(year), f"Q{quarter}"))
        year, quarter = (year, quarter - 1) if quarter > 1 else (year - 1, 4)
    return periods


def periods_statements(financials: pd.DataFrame, periods: list[tuple[str, str]]) -> pd.DataFrame:
    """The statement rows of `periods`: full-year rows for a fiscal year, single-quarter and point-in-time rows for a quarter."""
    wanted = pd.MultiIndex.from_frame(financials[["fy", "fq"]]).isin(periods)
    full_year = (financials["fq"] == "FY") & (financials["qtrs"] == "4")
    one_quarter = (financials["fq"] != "FY") & (financials["qtrs"] == "0")
    return financials[wanted & (full_year | one_quarter)]
