"""Find a stock or ETF by ticker or name (pure; SEC's lists and Yahoo's search come in as arguments).

Yahoo's search ranks the matches and knows funds' names, which SEC's fund list does not give. Only what SEC lists is
kept, since nothing else can be analyzed. The company whose ticker was typed exactly comes first (Yahoo misses some,
e.g. "brk.b"). When Yahoo is unreachable, SEC's company list is searched by itself.
"""

import logging
import re
from collections.abc import Callable, Iterable

from draupnir.models.errors import AnalysisError
from draupnir.models.search import STOCK, SearchHit

log = logging.getLogger(__name__)

SymbolSearch = Callable[[str], tuple[SearchHit, ...]]
"""text -> matching listings, best first; AnalysisError when the search cannot be reached."""

MAX_HITS = 8
MAX_TEXT = 60           # longer texts are cut: no ticker or fund name needs more
_PREFERRED = re.compile(r"-P[A-Z]?$", re.IGNORECASE)    # BAC-PL: SEC lists it, but its price is not the common stock's


def find(text: str, companies: Iterable[dict], is_listed_fund: Callable[[str], bool],
         symbols: SymbolSearch) -> list[SearchHit]:
    """At most MAX_HITS matches for `text`, best first. `companies` is SEC's list as {"ticker", "name"} dicts."""
    text = text.strip()[:MAX_TEXT]
    wanted = _normal(text)
    if not wanted:
        return []
    names = {_normal(entry["ticker"]): entry["name"] for entry in companies}
    try:
        found = [hit for hit in symbols(text)
                 if (_normal(hit.ticker) in names or is_listed_fund(hit.ticker)) and not _PREFERRED.search(hit.ticker)]
    except AnalysisError as exc:
        log.warning("search without Yahoo: %s", exc)
        found = _in_list(wanted, names)
    exact = [hit for hit in found if _normal(hit.ticker) == wanted]
    if not exact and wanted in names:
        exact = [SearchHit(wanted, names[wanted], STOCK)]    # a fund on this list (SPY) is recognized by its page
    return (exact + [hit for hit in found if hit not in exact])[:MAX_HITS]


def _normal(ticker: str) -> str:
    return ticker.strip().lower().replace(".", "-")


def _in_list(wanted: str, names: dict[str, str]) -> list[SearchHit]:
    """Companies whose ticker starts with the text, then those whose name contains it."""
    by_ticker = [t for t in names if t.startswith(wanted)]
    by_name = [t for t, name in names.items() if wanted in name.lower() and not t.startswith(wanted)]
    return [SearchHit(t, names[t], STOCK) for t in sorted(by_ticker, key=len) + by_name if not _PREFERRED.search(t)]
