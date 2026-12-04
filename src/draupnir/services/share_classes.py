"""Companies with several classes of common stock: share counts per class from each filing's cover
page, and one share count in units of the class a ticker trades.

companyfacts keeps only undivided facts, and a cover page with several classes reports one count per
class (StatementClassOfStockAxis), so such companies have no share count there (or a stale or
partial one). SEC's rendering of each filing's cover page (R1.htm) still lists every class:

    <tr class="rh"> Common Class A                                   a class's section starts
    <tr> Entity Common Stock, Shares Outstanding   ...  480,476     its count
    <tr> Trading Symbol                            BRK.A            its ticker (filings since 2019)

Equivalent shares = sum of each class's count x its weight, the weight being what one share of the
class is worth in shares of the ticker's class:
  Choice: weights come from today's prices of the listed classes (BRK.A / BRK.B = 1,500). A price
  ratio under 1.5 counts as 1: such classes share earnings equally and trade at a premium or discount
  for votes or liquidity (HEI vs HEI.A, GOOG vs GOOGL). Larger ratios are rounded to two significant
  digits. Classes with no listed ticker (META's class B, V's B and C) count as 1, which understates
  shares when they convert into more than one share each.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from draupnir.models.errors import AnalysisError
from draupnir.services import rendered_reports

SHARES_ROW = "dei_EntityCommonStockSharesOutstanding"
SYMBOL_ROW = "dei_TradingSymbol"
EQUAL_BELOW = 1.5       # price ratios below this count as equal classes


@dataclass(frozen=True)
class ShareClass:
    label: str              # normalized: "class a"; "" when the cover page does not name it
    shares: float
    symbol: str = ""


def parse_cover_page(text: str) -> tuple[ShareClass, ...]:
    """The share classes on a rendered cover page (R1.htm), in page order; () when it lists no count."""
    classes: list[ShareClass] = []
    symbols: dict[str, str] = {}                # class label -> its ticker, in whichever order the rows come
    factor = rendered_reports.scale(text, "shares")
    for row in rendered_reports.rows(text):
        label = _label(row.section) if row.section else ""
        if row.concept == SHARES_ROW:
            counts = [rendered_reports.number(value) for a, value in row.cells if "num" in a]
            counts = [c * factor for c in counts if c is not None]
            if len(counts) == 1:
                classes.append(ShareClass(label, counts[0]))
            else:                               # older layout: one column per class, unnamed
                classes.extend(ShareClass("", c) for c in counts)
        elif row.concept == SYMBOL_ROW and label:
            symbol = next((value for a, value in row.cells if value), "")
            if symbol:
                symbols[label] = symbol
    classes = [ShareClass(c.label, c.shares, symbols.get(c.label, "")) if c.label else c for c in classes]
    return tuple(c for c in classes if c.shares > 0)


def class_weights(classes: Sequence[ShareClass], ticker: str,
                  price: Callable[[str], float]) -> dict[str, float]:
    """Label -> worth of one share in shares of `ticker`'s class, for the listed classes whose
    weight is not 1. {} when `ticker`'s class is not among them. `price` raises AnalysisError when
    Yahoo has none; that class then counts as 1."""
    own = next((c for c in classes if _same_symbol(c.symbol, ticker)), None)
    if own is None:
        return {}
    own_price = price(ticker)
    weights = {}
    for share_class in classes:
        if not share_class.symbol or share_class is own or not share_class.label:
            continue
        try:
            ratio = price(share_class.symbol) / own_price
        except AnalysisError:   # no price: no evidence the class differs, so it counts as 1
            continue
        weight = _rounded(ratio)
        if weight != 1:
            weights[share_class.label] = weight
    return weights


def equivalent_shares(classes: Sequence[ShareClass], weights: Mapping[str, float]) -> float | None:
    """Shares in units of the ticker's class; None when the cover page lists none."""
    if not classes:
        return None
    return sum(c.shares * weights.get(c.label, 1.0) for c in classes)


def _rounded(ratio: float) -> float:
    big = ratio if ratio >= 1 else 1 / ratio
    if big < EQUAL_BELOW:
        return 1.0
    digits = 1 - int(math.floor(math.log10(big)))
    big = round(big, digits)
    return big if ratio >= 1 else 1 / big


def _label(text: str) -> str:
    """'Common Class A [Member]' and 'Class A' -> 'class a'."""
    text = re.sub(r"\[member\]|\bcommon\b|\bstock\b", " ", text.lower())
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text).split())


def _same_symbol(a: str, b: str) -> bool:
    def norm(s: str) -> str:
        return re.sub(r"[^A-Z0-9]", "", s.upper())
    return bool(a) and norm(a) == norm(b)
