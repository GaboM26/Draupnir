"""What services receive in place of a client: callables that cli.py wires to SEC, Yahoo and the market data.
They keep services pure (no network) and testable with plain functions."""

from collections.abc import Callable
from datetime import date

from draupnir.models.valuation import CapmInputs, EpsConsensus

PriceLookup = Callable[[str, date], float]
"""(ticker, date) -> closing price on that date or the next trading day."""

QuoteLookup = Callable[[str], tuple[float, date]]
"""ticker -> (latest price, its date); AnalysisError when there is none."""

ConsensusLookup = Callable[[str], EpsConsensus]
"""ticker -> analysts' EPS estimates today; AnalysisError when there are none."""

CapmLookup = Callable[[str, date], CapmInputs]
"""(ticker, day) -> beta over the five years up to `day` and the risk-free rate on it (services/market.py);
AnalysisError when there are not enough prices."""
