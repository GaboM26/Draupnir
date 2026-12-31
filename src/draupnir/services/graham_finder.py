"""Finds the listed companies that meet Graham's quality criteria: a search of all of them, run in the background.

1. Candidates (`candidates`): SEC's frames give one figure for every company in one request, so a few dozen requests
   rule out most of the ~6,000 listed ones. Only a figure that settles it counts, since both grades need these:
   - a loss in any of the last five calendar years (criteria 2 and 3; `LOSS_YEARS`);
   - current assets under 1.5 x current liabilities (1-A, 2-A) on each of the last six quarter ends that has both. The
     fiscal year's end is one of them; it is not known which, as fiscal years end in any month;
   - no such totals at all (banks, insurers, REITs, homebuilders): without them there is no grade.
2. Each candidate gets the full rating of the Graham page (services/graham.py), from its own filings. Those graded
   Defensive or Enterprising are kept, with whether today's price meets that grade's price criteria.

Choices: companies on an exchange only, not over the counter; one ticker per company, the first SEC lists. A search
in which most candidates could not be rated (SEC or Yahoo down) counts as failed and the last report is kept.
The last report is the one thing Draupnir writes to disk: a search takes about 40 minutes.
"""

import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from draupnir.models.errors import AnalysisError
from draupnir.models.graham import GrahamRating, Outcome
from draupnir.models.graham_finder import FinderReport, FinderStatus, GrahamMatch

log = logging.getLogger(__name__)

Frame = Callable[[str, str], Mapping[int, float]]
"""(us-gaap tag, period such as "CY2025" or "CY2025Q4I") -> CIK -> value in USD; empty when SEC has none."""

Rate = Callable[[str], tuple[GrahamRating, str | None]]
"""ticker -> (its Graham rating, its sector); AnalysisError when it cannot be rated."""

NET_INCOME, CURRENT_ASSETS, CURRENT_LIABILITIES = "NetIncomeLoss", "AssetsCurrent", "LiabilitiesCurrent"
LOSS_YEARS = 5              # this year and the four before: the last five fiscal years reach back at least that far
QUARTER_ENDS = 6            # the latest 10-K's year end is at most this many quarters back
LOWEST_CURRENT_RATIO = 1.5  # the enterprising investor's; the defensive one's is higher
GRADES = ("Defensive", "Enterprising")
WORKERS = 4                 # companies rated at once (SEC allows ten requests a second)


def candidates(listed: Mapping[int, str], frame: Frame, today: date) -> list[str]:
    """The tickers of `listed` (CIK -> ticker) that may be graded, by what SEC's frames show."""
    losses = {cik for year in range(today.year - LOSS_YEARS + 1, today.year + 1)
              for cik, income in frame(NET_INCOME, f"CY{year}").items() if income <= 0}
    liquid = set()
    for back in range(QUARTER_ENDS):
        year, quarter = divmod(today.year * 4 + (today.month - 1) // 3 - back, 4)
        period = f"CY{year}Q{quarter + 1}I"
        assets, liabilities = frame(CURRENT_ASSETS, period), frame(CURRENT_LIABILITIES, period)
        liquid |= {cik for cik in assets.keys() & liabilities.keys()
                   if assets[cik] >= LOWEST_CURRENT_RATIO * liabilities[cik]}
    return [ticker for cik, ticker in listed.items() if cik in liquid - losses]


def match(rating: GrahamRating, sector: str | None) -> GrahamMatch | None:
    """The company as found, when it is graded."""
    if rating.grade not in GRADES:
        return None
    category = rating.defensive if rating.grade == GRADES[0] else rating.enterprising
    passes = {Outcome.PASS: True, Outcome.FAIL: False}.get(category.price_outcome)
    return GrahamMatch(rating.ticker, rating.company_name, sector, rating.grade, rating.fiscal_year,
                       category.current_price, rating.price_date, category.intrinsic_value_name,
                       category.intrinsic_value, passes)


def cheapest_first(match: GrahamMatch) -> tuple:
    return (match.price_passes is not True, match.discount is None, -(match.discount or 0), match.ticker)


class GrahamFinder:
    """One search at a time, on threads that do not keep the process alive, and the last report, kept in `file`."""

    def __init__(self, listed: Callable[[], Mapping[int, str]], frame: Frame, rate: Rate, file: Path,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._listed, self._frame, self._rate, self._file, self._now = listed, frame, rate, file, now
        self._lock = threading.Lock()
        self._running = False
        self._checked, self._total, self._error = 0, None, ""
        self._matches: list[GrahamMatch] = []
        self._report = _read(file)

    def status(self) -> FinderStatus:
        with self._lock:
            return FinderStatus(self._running, self._checked, self._total, len(self._matches), self._error, self._report)

    def start(self) -> None:
        """Start a search; nothing when one is running."""
        with self._lock:
            if self._running:
                return
            self._running, self._checked, self._total, self._error, self._matches = True, 0, None, "", []
        threading.Thread(target=self._run, name="graham-finder", daemon=True).start()

    def _run(self) -> None:
        report, error = None, ""
        try:
            report = self._search()
            _write(self._file, report)
        except AnalysisError as exc:
            error = str(exc)
        except Exception as exc:        # on a thread of its own: nobody else would report it
            log.exception("the Graham search failed")
            error = ("The results could not be saved; they are gone after a restart." if report
                     else f"The search failed ({type(exc).__name__}).")
        with self._lock:
            self._running, self._error, self._report = False, error, report or self._report

    def _search(self) -> FinderReport:
        listed = self._listed()
        tickers = candidates(listed, self._frame, self._now().date())
        log.info("Graham search: %d of %d listed companies to rate", len(tickers), len(listed))
        with self._lock:
            self._total = len(tickers)
        unrated = self._rate_all(self._rate_all(tickers), last_try=True)    # a source may have failed only for a moment
        if len(unrated) * 2 >= len(tickers):
            raise AnalysisError(f"{len(unrated)} of {len(tickers)} companies could not be rated: SEC or Yahoo Finance "
                                "may be down. Try again later.")
        return FinderReport(self._now(), len(listed), len(tickers) - len(unrated), len(unrated),
                            tuple(sorted(self._matches, key=cheapest_first)))

    def _rate_all(self, tickers: list[str], last_try: bool = False) -> list[str]:
        """Rate each company, keeping those found; the ones that could not be rated, which count as checked on the last
        try only."""
        waiting, unrated = iter(tickers), []

        def work() -> None:
            while True:
                with self._lock:
                    ticker = next(waiting, None)
                if ticker is None:
                    return
                found, rated = None, False
                try:
                    found, rated = match(*self._rate(ticker)), True
                except AnalysisError as exc:
                    log.info("Graham search: %s not rated: %s", ticker.upper(), exc)
                except Exception:       # one company never stops the others
                    log.exception("Graham search: %s failed", ticker.upper())
                with self._lock:
                    if not rated:
                        unrated.append(ticker)
                    if rated or last_try:
                        self._checked += 1
                    if found is not None:
                        self._matches.append(found)

        # Not a ThreadPoolExecutor: at exit Python waits until its queue is done.
        threads = [threading.Thread(target=work, name=f"graham-finder-{n}", daemon=True) for n in range(WORKERS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return unrated


def _write(file: Path, report: FinderReport) -> None:
    """Whole or not at all: a file cut short by an exit would lose the last report."""
    file.parent.mkdir(parents=True, exist_ok=True)
    unfinished = file.with_suffix(".tmp")
    unfinished.write_text(json.dumps(asdict(report), default=lambda day: day.isoformat(), indent=1), encoding="utf-8")
    unfinished.replace(file)


def _read(file: Path) -> FinderReport | None:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        matches = tuple(GrahamMatch(**{**row, "price_date": row["price_date"] and date.fromisoformat(row["price_date"])})
                        for row in data["matches"])
        return FinderReport(**{**data, "finished": datetime.fromisoformat(data["finished"]), "matches": matches})
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:       # unreadable, or written by another version
        log.warning("the saved Graham search %s cannot be read (%s); search again", file, exc)
        return None
