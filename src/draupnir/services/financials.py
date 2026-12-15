"""Compare a financial company with others on the measures that matter for one (pure; page /stock/<ticker>/financials).

Two choices live here and nowhere else, so either can change without touching the pages, which show whatever groups of
measures and whatever peers they are given:
  GROUPS      which groups of services/ratios.py are compared. Adding "Valuation" compares valuation too.
  peer_set    whom a company is compared with. Today one list for everyone; small banks are to be compared with banks
              of similar market value (owner, 2026-12-15).
"""

from draupnir.models.errors import AnalysisError
from draupnir.models.ratios import PeerSet, RatioGroup, RatioReport
from draupnir.services.industry import FINANCIALS

GROUPS = ("Financials",)

LARGE_US = PeerSet("Large US financial companies", ("jpm", "c", "axp", "v", "bac"))


def require_financial(ticker: str, sector: str | None) -> None:
    if sector != FINANCIALS:
        raise AnalysisError(f"{ticker.upper()} is not in the Financials sector ({sector or 'sector not classified'}).")


def peer_set(ticker: str) -> PeerSet:
    """Whom `ticker` is compared with, itself left out."""
    return PeerSet(LARGE_US.name, tuple(t for t in LARGE_US.tickers if t != ticker.lower()))


def compared(report: RatioReport) -> tuple[RatioGroup, ...]:
    """The groups of the company's ratio report that are compared."""
    return tuple(group for group in report.groups if group.name in GROUPS)
