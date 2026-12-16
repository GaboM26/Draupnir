"""The abstract valuation calculator.

A model is a subclass of ValuationModel. To add or replace one, write a subclass,
fill in `name`, `label`, `default_params`, and `calculate`, and register it in
services/valuation/__init__.py. The API and CLI only talk to this interface.

Models are pure: they receive the company's statement rows and a price lookup, and
return a ValuationResult. They never touch the database or the network themselves.
"""

import math
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import ClassVar

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import PERCENT, CapmInputs, EpsConsensus, Step, ValuationResult
from draupnir.services import market

PriceLookup = Callable[[str, date], float]
"""(ticker, date) -> closing price on that date or the next trading day."""

QuoteLookup = Callable[[str], tuple[float, date]]
"""ticker -> (latest price, its date); AnalysisError when there is none."""

ConsensusLookup = Callable[[str], EpsConsensus]
"""ticker -> analysts' EPS estimates today; AnalysisError when there are none."""

CapmLookup = Callable[[str, date], CapmInputs]
"""(ticker, day) -> beta over the five years up to `day` and the risk-free rate on it (services/market.py);
AnalysisError when there are not enough prices."""

FALLBACK_DISCOUNT = 0.09       # discount rate when none is given and CAPM has no prices
EQUITY_RISK_PREMIUM = market.EQUITY_RISK_PREMIUM
GROWTH_LIMITS = (0.0, 0.20)     # a growth rate is held between these: high rates rarely last
GROWTH_LABEL = "Growth rate"


class ValuationModel(ABC):
    name: ClassVar[str]
    """Stable identifier used in URLs and the CLI, e.g. 'dcf'."""
    label: ClassVar[str]
    """Human-readable name, e.g. 'Discounted Cash Flow'."""

    @abstractmethod
    def default_params(self) -> dict[str, float | None]:
        """User-tunable parameters and their defaults (growth rate, discount rate, ...). A default of
        None means the model derives the value from the company's own figures."""

    @abstractmethod
    def calculate(
        self,
        ticker: str,
        fiscal_period: str,
        financials: pd.DataFrame,
        price: PriceLookup,
        params: Mapping[str, float | None],
        consensus: ConsensusLookup | None = None,
        capm: CapmLookup | None = None,
    ) -> ValuationResult:
        """Value `ticker` as of `fiscal_period` (e.g. '2019Q3') from its statement rows. A growth rate
        left as None comes from `consensus` (analysts' estimates) when valuing the latest period; a
        discount rate left as None (models that take one) from `capm` (CAPM cost of equity).

        Raises AnalysisError when the rows lack what the model needs.
        """

    def parse_params(self, given: Mapping[str, str]) -> dict[str, float | None]:
        """`default_params` with the user's text values (e.g. {"growth": "0.1"}) applied over them;
        a blank value keeps the default."""
        params = self.default_params()
        for key, text in given.items():
            if key not in params:
                raise AnalysisError(f"Unknown parameter {key!r}; {self.name} takes {', '.join(params)}.")
            if not text.strip():
                continue
            try:
                value = float(text)
            except ValueError:
                raise AnalysisError(f"{key} must be a number, got {text!r}.") from None
            if not math.isfinite(value):
                raise AnalysisError(f"{key} must be a finite number, got {text!r}.")
            params[key] = value
        return params


MAX_YEARS = 50      # no projection is longer: each year is a line of the answer, and anyone can ask


def whole_years(params: Mapping[str, float | None], key: str) -> int:
    """params[key], a number of years, as an int; a fractional or non-finite value or one over MAX_YEARS is an
    AnalysisError, never truncated."""
    value = params[key]
    if not math.isfinite(value) or value != int(value):
        raise AnalysisError(f"{key} must be a whole number, got {value}.")
    if value > MAX_YEARS:
        raise AnalysisError(f"{key} can be at most {MAX_YEARS}, got {int(value)}.")
    return int(value)


def held(rate: float, how: str) -> tuple[float, str]:
    """`rate` held to GROWTH_LIMITS, and `how` saying so when it was."""
    low, high = GROWTH_LIMITS
    kept = min(max(rate, low), high)
    return kept, how if kept == rate else f"{how} = {rate}, held to {low}-{high}"


def consensus_growth(ticker: str, financials: pd.DataFrame, end: str,
                     consensus: ConsensusLookup | None) -> tuple[float | None, str]:
    """Analysts' expected annual EPS growth for a valuation as of `end` (YYYYMMDD): their five-year rate
    when they give one, else their EPS estimate for next fiscal year against the last reported year,
    annualized over the two years; held to GROWTH_LIMITS. (rate, how it was found); rate None, with
    the reason, when there is no usable estimate. Only the latest loaded period uses today's estimates."""
    if consensus is None:
        return None, "no analyst estimates on this server"
    if end < financials["data_date"].max():
        return None, "analysts' estimates are today's; this is a past period"
    try:
        estimate = consensus(ticker)
    except AnalysisError as exc:
        return None, str(exc)
    rate, how = expected_eps_growth(estimate)
    return (None, how) if rate is None else held(rate, how)


def expected_eps_growth(estimate: EpsConsensus) -> tuple[float | None, str]:
    """Analysts' expected annual EPS growth, not held to any limit: their five-year rate when they give
    one, else next fiscal year's estimate against the last reported year, annualized over the two years.
    (rate, how it was found); rate None, with the reason, when a loss makes it meaningless."""
    source = f"analysts' consensus, {estimate.analysts} analysts (Yahoo Finance)"
    if estimate.long_term_growth is not None:
        return round(estimate.long_term_growth, 4), f"{estimate.long_term_growth} (five-year EPS growth, {source})"
    if estimate.last_year_eps <= 0 or estimate.next_year_eps <= 0:
        return None, (f"analysts' EPS {estimate.last_year_eps} (last year) -> {estimate.next_year_eps} (next year) "
                      "includes a loss; no growth rate")
    rate = round((estimate.next_year_eps / estimate.last_year_eps) ** (1 / 2) - 1, 4)
    return rate, (f"({estimate.next_year_eps} (next fiscal year, estimate) / {estimate.last_year_eps} "
                  f"(last fiscal year))^(1/2) - 1 ({source})")


DISCOUNT_LABEL = "Discount rate"


def capm_discount(ticker: str, day, params: Mapping[str, float | None],
                  capm: CapmLookup | None) -> tuple[float, list[Step], list[str]]:
    """A model's discount rate, the steps that show where it came from and warnings: params["discount"]
    when given, else the CAPM cost of equity as of `day` (see `equity_cost`)."""
    if params["discount"] is not None:
        return params["discount"], [Step(DISCOUNT_LABEL, params["discount"], "given", PERCENT)], []
    rate, steps, _, warning = equity_cost(ticker, day, params["premium"], capm, DISCOUNT_LABEL)
    return rate, steps, [warning] if warning else []


def equity_cost(ticker: str, day, premium: float, capm: CapmLookup | None,
                label: str) -> tuple[float, list[Step], CapmInputs | None, str | None]:
    """The CAPM cost of equity as of `day`, the steps that show it (the last one named `label`), the
    CAPM inputs and a warning; FALLBACK_DISCOUNT, no inputs and a warning saying why when CAPM has no prices."""
    if capm is None:
        reason = "no market prices on this server"
    else:
        try:
            inputs = capm(ticker, day)
        except AnalysisError as exc:
            reason = str(exc)
        else:
            beta = inputs.beta
            rate, formula = market.cost_of_equity(inputs, premium)
            return rate, [
                Step("Risk-free rate", inputs.risk_free, f"10-year US Treasury yield on {inputs.day}", PERCENT),
                Step("Beta (adjusted)", beta.adjusted,
                     f"2/3 x {beta.raw} (raw: {beta.months} monthly returns vs {beta.market}, "
                     f"{beta.first} to {beta.last}) + 1/3"),
                Step("Equity risk premium", premium, "given" if premium != market.EQUITY_RISK_PREMIUM
                     else "Kroll's recommended US premium", PERCENT),
                Step(label, rate, f"{formula}; CAPM cost of equity", PERCENT),
            ], inputs, None
    return (FALLBACK_DISCOUNT, [Step(label, FALLBACK_DISCOUNT, f"{FALLBACK_DISCOUNT} (default): {reason}", PERCENT)], None,
            f"Cost of equity assumed at {FALLBACK_DISCOUNT:.0%}, not measured from the market: {reason}.")


def growth_step(rate: float, how: str) -> Step:
    return Step(GROWTH_LABEL, rate, how, PERCENT)


def period_end(rows: pd.DataFrame, year: str, quarter: str) -> str:
    """Latest `data_date` (YYYYMMDD) among `rows` filed for fiscal `year` + `quarter`."""
    dates = rows.loc[(rows["fy"] == year) & (rows["fq"] == quarter), "data_date"].dropna()
    if dates.empty:
        raise AnalysisError(f"No single-quarter figures loaded for {year}{quarter}.")
    return dates.max()


def parse_data_date(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def cents(amount: float) -> float:
    """Round to cents. Models round every intermediate amount, so each displayed step can be
    recomputed by hand from the steps before it."""
    return round(amount, 2)


def millions(amount: float) -> str:
    """Company-level amount for a step formula, in millions: 26195000000 -> '26,195.0'."""
    return f"{amount / 1_000_000:,.1f}"


# --- Total debt on a balance sheet (DCF, ratios, financial summary) ----------------------------------

DEBT_NONCURRENT = ("Long-Term Debt (Non-current)", "Long Term Debt And Capital Lease Obligations",
                   "Unsecured Long Term Debt", "Long Term Debt And Finance Leases (Non-current)")  # BS
DEBT_CURRENT = ("Long-Term Debt (Current)", "Long Term Debt And Capital Lease Obligations (Current)")  # BS
DEBT_CURRENT_TOTAL = ("Debt (Current)",)          # BS: all debt due within a year, borrowings included
DEBT_INCLUDING_CURRENT = ("Long Term Debt And Capital Lease Obligations Including Current Maturities",
                          "Long Term Debt", "Senior Notes",
                          "Debt And Capital Lease Obligations")                         # BS, used when no split is filed
SHORT_TERM_BORROWINGS = ("Short-Term Borrowings", "Commercial Paper")                   # BS


def total_debt(value: Callable[[tuple[str, ...]], float | None], notes: list[str]) -> float:
    """Short- plus long-term debt on a filed balance sheet, `value` reading its lines; a balance sheet
    with no debt line counts as zero debt (noted). Debt due within a year is the filed total (DebtCurrent)
    or the sum of its parts, whichever is larger: filers differ on whether the total takes in the
    borrowings they also show apart, and the larger never counts one debt twice."""
    short_term = value(SHORT_TERM_BORROWINGS) or 0.0
    noncurrent = value(DEBT_NONCURRENT)
    if noncurrent is not None:
        return noncurrent + max(value(DEBT_CURRENT_TOTAL) or 0.0, (value(DEBT_CURRENT) or 0.0) + short_term)
    including_current = value(DEBT_INCLUDING_CURRENT)
    if including_current is not None:
        return including_current + short_term
    if short_term:
        return short_term
    notes.append("No debt line on the balance sheet; counted as zero debt.")
    return 0.0
