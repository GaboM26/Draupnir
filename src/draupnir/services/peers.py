"""Industry medians of the key ratios, from a company's industry peers, loaded in the background.

Peers are the largest companies Yahoo Finance lists in the company's industry. Each peer's ratios are
computed by services/ratios.py, from its own SEC filings at today's price, exactly as for the company
itself; the median of each ratio is then taken over the peers that have a value. Nothing is written to
disk: an industry is loaded on first request, kept for `max_age`, then reloaded in the background
(the old medians are shown meanwhile).

Choices: the company itself is left out of its own median; a ratio needs MIN_PEERS peers with a value
for a median; at most MAX_PEERS peers per industry, in Yahoo's order (largest first); per-share dollar
amounts (book value per share) and company-wide ones (loan loss provision) get no median, since they do not compare across companies.
"""

import logging
import statistics
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from draupnir.models.errors import AnalysisError
from draupnir.models.ratios import LOADING, READY, UNAVAILABLE, USD, USD_MILLIONS, IndustryComparison, RatioReport

log = logging.getLogger(__name__)

IndustryLookup = Callable[[str], tuple[str, tuple[str, ...]]]
"""ticker -> (industry name, its largest companies' tickers); AnalysisError when there is none."""

PeerReport = Callable[[str], RatioReport]
"""ticker -> its ratio report at today's price; AnalysisError when it cannot be computed."""

MIN_PEERS = 3
MAX_PEERS = 20
WORKERS = 4         # peers loaded at once, across all industries (SEC allows 10 requests a second)


@dataclass
class _Industry:
    name: str
    tickers: tuple[str, ...]
    values: dict[str, dict[str, float]] = field(default_factory=dict)  # peer -> ratio name -> value
    loaded_at: datetime | None = None
    loading: bool = False
    first_load: threading.Event = field(default_factory=threading.Event)


class IndustryMedians:
    def __init__(self, industry: IndustryLookup, report: PeerReport, max_age: timedelta = timedelta(hours=12),
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._industry_of = industry
        self._report = report
        self._max_age = max_age
        self._now = now
        self._lock = threading.Lock()
        self._industries: dict[str, _Industry] = {}
        self._pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="peer")

    def lookup(self, ticker: str) -> IndustryComparison:
        """The comparison as it stands now; starts loading the industry when it is missing or stale."""
        ticker = ticker.lower()
        try:
            name, tickers = self._industry_of(ticker)
        except AnalysisError as exc:
            return IndustryComparison(UNAVAILABLE, message=str(exc))
        with self._lock:
            entry = self._industries.get(name)
            if entry is None:
                entry = self._industries[name] = _Industry(name, tuple(t.lower() for t in tickers[:MAX_PEERS]))
            stale = entry.loaded_at is None or self._now() - entry.loaded_at > self._max_age
            if stale and not entry.loading:
                entry.loading = True
                threading.Thread(target=self._load, args=(entry,), name=f"industry {name}", daemon=True).start()
            if entry.loaded_at is None:
                return IndustryComparison(LOADING, name, message=f"Loading {name}: {len(entry.tickers)} companies")
            return _comparison(entry, ticker)

    def wait(self, ticker: str, timeout: float) -> IndustryComparison:
        """Like `lookup`, but waits up to `timeout` seconds for an industry's first load."""
        comparison = self.lookup(ticker)
        if comparison.state == LOADING:
            with self._lock:
                entry = self._industries[comparison.industry]
            entry.first_load.wait(timeout)
            comparison = self.lookup(ticker)
        return comparison

    def _load(self, entry: _Industry) -> None:
        values: dict[str, dict[str, float]] = {}
        for ticker, report in zip(entry.tickers, self._pool.map(self._peer, entry.tickers)):
            if report is not None:
                values[ticker] = {r.name: r.value for g in report.groups for r in g.ratios
                                  if r.value is not None and r.kind not in (USD, USD_MILLIONS)}
        log.info("industry %s: figures for %d of %d companies", entry.name, len(values), len(entry.tickers))
        with self._lock:
            entry.values, entry.loaded_at, entry.loading = values, self._now(), False
        entry.first_load.set()

    def _peer(self, ticker: str) -> RatioReport | None:
        """A peer's report, or None when it has none; a peer that fails never stops the others."""
        try:
            return self._report(ticker)
        except AnalysisError as exc:
            log.info("peer %s skipped: %s", ticker.upper(), exc)
        except Exception:
            log.exception("peer %s failed", ticker.upper())
        return None


def _comparison(entry: _Industry, ticker: str) -> IndustryComparison:
    peers = {t: v for t, v in entry.values.items() if t != ticker}
    by_ratio: dict[str, list[float]] = {}
    for ratios in peers.values():
        for name, value in ratios.items():
            by_ratio.setdefault(name, []).append(value)
    medians = {name: (statistics.median(vals), len(vals)) for name, vals in by_ratio.items() if len(vals) >= MIN_PEERS}
    message = "" if medians else f"Too few {entry.name} companies with SEC figures for a median ({len(peers)})"
    return IndustryComparison(READY, entry.name, tuple(t.upper() for t in peers), medians, message)
