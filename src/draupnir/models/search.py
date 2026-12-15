"""Output of the security search."""

from dataclasses import dataclass

STOCK, FUND = "stock", "fund"


@dataclass(frozen=True)
class SearchHit:
    ticker: str     # lower case, as the pages take it
    name: str
    kind: str       # STOCK or FUND: which analysis pages it has
