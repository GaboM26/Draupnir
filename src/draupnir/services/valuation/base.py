"""The abstract valuation calculator.

A model is a subclass of ValuationModel. To add or replace one, write a subclass,
fill in `name`, `label`, `default_params`, and `calculate`, and register it in
services/valuation/__init__.py. The API and CLI only talk to this interface.

Models are pure: they receive the company's statement rows and a price lookup, and
return a ValuationResult. They never touch the database or the network themselves.
"""

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import ClassVar

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.valuation import PERCENT, CapmInputs, Caution, Step, ValuationResult
from draupnir.services import industry, market
from draupnir.services.eps import measured_growth
from draupnir.services.growth import expected_eps_growth, held
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup
from draupnir.utils.helpers import cents

FALLBACK_DISCOUNT = 0.09       # discount rate when none is given and CAPM has no prices
EQUITY_RISK_PREMIUM = market.EQUITY_RISK_PREMIUM
GROWTH_LABEL = "Growth rate"


class ValuationModel(ABC):
    name: ClassVar[str]
    """Stable identifier used in URLs and the CLI, e.g. 'dcf'."""
    label: ClassVar[str]
    """Human-readable name, e.g. 'Discounted Cash Flow'."""
    blank: ClassVar[dict[str, str]] = {}
    """What a parameter left blank (default None) becomes, in a few words, e.g. {'discount': 'CAPM'}."""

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
        sic: int | None = None,
    ) -> ValuationResult:
        """Value `ticker` as of `fiscal_period` (e.g. '2019Q3') from its statement rows. A growth rate
        left as None comes from `consensus` (analysts' estimates) when valuing the latest period; a
        discount rate left as None (models that take one) from `capm` (CAPM cost of equity);
        a highest sale P/E left as None (models that sell at a past P/E) from the industry of `sic`, SEC's code.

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


DISCOUNT_LABEL = "Discount rate"


def capm_discount(ticker: str, day, params: Mapping[str, float | None],
                  capm: CapmLookup | None) -> tuple[float, list[Step], list[Caution]]:
    """A model's discount rate, the steps that show where it came from and warnings: params["discount"]
    when given, else the CAPM cost of equity as of `day` (see `equity_cost`)."""
    if params["discount"] is not None:
        return params["discount"], [Step(DISCOUNT_LABEL, params["discount"], "given", PERCENT, "discount")], []
    rate, steps, _, warning = equity_cost(ticker, day, params["premium"], capm, DISCOUNT_LABEL, "discount")
    return rate, steps, [warning] if warning else []


def equity_cost(ticker: str, day, premium: float, capm: CapmLookup | None,
                label: str, key: str = "") -> tuple[float, list[Step], CapmInputs | None, Caution | None]:
    """The CAPM cost of equity as of `day`, the steps that show it (the last one with `label` and `key`), the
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
                     else "Kroll's recommended US premium", PERCENT, "premium"),
                Step(label, rate, f"{formula}; CAPM cost of equity", PERCENT, key),
            ], inputs, None
    return (FALLBACK_DISCOUNT, [Step(label, FALLBACK_DISCOUNT, f"{FALLBACK_DISCOUNT} (default): {reason}", PERCENT, key, True)], None,
            Caution(f"Cost of equity assumed at {FALLBACK_DISCOUNT:.0%}",
                    f"Cost of equity assumed at {FALLBACK_DISCOUNT:.0%}, not measured from the market: {reason}."))


def sale_pe_limit(params: Mapping[str, float | None], sic: int | None) -> tuple[float, Step]:
    """The highest P/E a model may sell at, and the step showing it: params["max_pe"] when given, else the industry's
    (services/industry.pe_limit). Past P/Es over it paid for growth the company has had since."""
    given = params["max_pe"]
    if given is not None:
        if cents(given) <= 0:
            raise AnalysisError(f"max_pe must be positive, got {given}.")
        limit, how, fallback = cents(given), "the max P/E given", False
    else:
        limit, name = industry.pe_limit(sic)
        fallback = name is None
        how = f"the limit for {name}, SEC code {sic}" if name else "the default; its industry has no limit of its own"
    limit = int(limit) if limit == int(limit) else limit
    return limit, Step("Highest P/E for the sale", limit, how, key="max_pe", fallback=fallback)


def limited_from(pe: float, limit: float) -> str:
    """Shown after a P/E that `limit` holds down: ", limited from 282.14"."""
    return f", limited from {pe}" if pe > limit else ""


def past_eps_growth(financials: pd.DataFrame, end: str) -> float | None:
    """The company's own yearly EPS growth over ten fiscal years, beside what a price assumes; None when it cannot be
    measured or ends in a loss, which is no growth rate."""
    rate, _ = measured_growth(financials, end)
    return None if rate is None or rate <= -1 else rate


def growth_step(rate: float, how: str, fallback: bool = False) -> Step:
    return Step(GROWTH_LABEL, rate, how, PERCENT, "growth", fallback)


def sale_pe_step(sale_pe: float, typical: float) -> Step:
    """The P/E a model sells at: its median past P/E, or the limit that holds it down."""
    return Step("P/E at the sale", sale_pe, f"median past P/E{limited_from(typical, sale_pe)}", key="sale_pe")


def dollars(amount: float) -> str:
    """A per-share amount in a sentence: "$4.06", "-$2.06"."""
    return f"{'-' if amount < 0 else ''}${abs(amount):,.2f}"


def millions(amount: float) -> str:
    """Company-level amount for a step formula, in millions: 26195000000 -> '26,195.0'."""
    return f"{amount / 1_000_000:,.1f}"
