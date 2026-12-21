"""A portfolio of positions (a brokerage positions export) and its analysis (services/portfolio.py)."""

from dataclasses import dataclass
from datetime import date

from draupnir.models.valuation import Beta


@dataclass(frozen=True)
class Position:
    """One holding, every account's lots of the same symbol together. Cash (money market, pending activity) has no
    symbol to price: `symbol` None."""

    symbol: str | None          # SEC-style ticker (BRK.B), None for cash
    description: str
    quantity: float | None
    price: float | None         # last price in the export
    value: float                # USD
    cost_basis: float | None    # USD, None when the export gives none (cash)

    @property
    def is_cash(self) -> bool:
        return self.symbol is None

    @property
    def is_short(self) -> bool:
        return self.quantity is not None and self.quantity < 0

    @property
    def gain(self) -> float | None:
        """Unrealized gain. A short's value is negative (what buying back would cost) and its cost basis is what
        the sale brought in, so its gain is the proceeds less the cost to buy back."""
        if self.cost_basis is None:
            return None
        return abs(self.cost_basis) + self.value if self.is_short else self.value - self.cost_basis

    @property
    def gain_rate(self) -> float | None:
        return self.gain / abs(self.cost_basis) if self.cost_basis else None


@dataclass(frozen=True)
class Portfolio:
    positions: tuple[Position, ...]
    as_of: date | None          # when the export was made, when it says
    skipped: tuple[Position, ...] = ()   # rows left out of the analysis (options and other contracts), as exported

    @property
    def value(self) -> float:
        """Of the positions analyzed (skipped rows left out)."""
        return sum(p.value for p in self.positions)

    @property
    def cost_basis(self) -> float:
        """What the positions with a cost basis cost (a short's: what its sale brought in)."""
        return sum(abs(p.cost_basis) for p in self.positions if p.cost_basis is not None)

    @property
    def gain(self) -> float:
        """Unrealized gain of the positions with a cost basis: the brokerage's total gain/loss."""
        return sum(p.gain for p in self.positions if p.gain is not None)

    @property
    def gain_rate(self) -> float | None:
        """Gain on cost, as the brokerage shows it. Not a yearly rate: the export does not say when each lot was bought."""
        return self.gain / self.cost_basis if self.cost_basis else None


@dataclass(frozen=True)
class Metrics:
    """Risk and return of a monthly total-return series over the analysis window (services/portfolio.metrics).
    Rates are annual fractions unless the name says monthly; None where not defined."""

    annual_return: float        # compound annual growth rate
    volatility: float           # standard deviation of monthly returns x sqrt(12)
    sharpe: float | None        # annual excess return over T-bills / annualized standard deviation of excess returns
    sortino: float | None       # annual excess return / annualized downside deviation (months below T-bills)
    max_drawdown: float         # largest fall from a month-end peak, a positive fraction
    beta: Beta
    alpha: float | None         # Jensen's alpha: annual excess return not explained by beta x the market's
    treynor: float | None       # annual excess return / beta
    correlation: float          # with the market; R squared = correlation squared
    tracking_error: float | None   # annualized standard deviation of (return - market return)
    information_ratio: float | None  # annual return over the market / tracking error
    var_95: float               # monthly value at risk: the loss exceeded in the worst 5% of months (historical)

    @property
    def r_squared(self) -> float:
        return self.correlation ** 2


@dataclass(frozen=True)
class Holding:
    """A position with what the analysis adds to it."""

    position: Position
    weight: float                   # fraction of the portfolio's value
    is_fund: bool                   # an ETF or mutual fund: one position, but many securities
    beta: Beta | str | None         # its own beta, why there is none (str), or None for cash
    risk_share: float | None        # its share of the backtest's return variance (sums to 1 over those in it)


@dataclass(frozen=True)
class Classification:
    """Where a stock sits: its GICS-style sector and SEC's industry title, None where SEC gives none."""

    sector: str | None
    industry: str | None


@dataclass(frozen=True)
class Part:
    """A slice of the portfolio and the holdings in it, (symbol, weight of the portfolio), largest first."""

    name: str
    weight: float
    holdings: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class Sector:
    """A sector's slice: its stocks by SEC industry, and the funds' share in it (Yahoo's sector weights)."""

    name: str
    weight: float
    industries: tuple[Part, ...]            # largest first
    funds: tuple[tuple[str, float], ...]    # (fund, weight of the portfolio), largest first


@dataclass(frozen=True)
class Breakdown:
    sectors: tuple[Sector, ...]             # largest first; cash, bonds, other assets, no sector data among them
    market: tuple[tuple[str, float], ...]   # the S&P 500's (SPY's) sector weights; empty when Yahoo has none
    stocks: float                           # weights of single stocks, funds and cash
    funds: float
    cash: float


@dataclass(frozen=True)
class FundBreakdown:
    """A stock fund by sector (Yahoo's current weights), each opening onto the industries of its largest holdings."""

    sectors: tuple[Sector, ...]             # as a Breakdown's; the industries end with the sector's other holdings
    market: tuple[tuple[str, float], ...]   # the S&P 500's (SPY's) sector weights; empty when Yahoo has none
    as_of: date                             # of the holdings (N-PORT)
    largest: int                            # how many stocks there are among the largest holdings
    largest_weight: float                   # their fraction of the fund
    placed_weight: float                    # the part of it with a known sector and industry


@dataclass(frozen=True)
class PortfolioWarning:
    level: str      # "high" or "note"
    text: str


@dataclass(frozen=True)
class Backtest:
    """Today's weights held over the window's months."""

    portfolio_metrics: Metrics
    market_metrics: Metrics             # the same measures for the market (SPY), to compare with
    months: int
    first: date                         # first and last month-end of the window
    last: date
    risk_free: float                    # average T-bill yield over the window, annual fraction
    excluded: tuple[tuple[str, str], ...] = ()   # (symbol, why) of holdings left out; the rest re-weighted


@dataclass(frozen=True)
class PortfolioReport:
    portfolio: Portfolio
    holdings: tuple[Holding, ...]       # largest first
    cash_weight: float
    herfindahl: float                   # sum of squared weights of the securities (cash left out), 0-1
    top_five_weight: float              # of the whole portfolio
    warnings: tuple[PortfolioWarning, ...]
    backtest: Backtest | None           # None when it cannot be run: see backtest_note
    backtest_note: str = ""
    breakdown: Breakdown | None = None

    @property
    def effective_positions(self) -> float | None:
        """1 / Herfindahl: how many equal-weight positions would be as concentrated."""
        return 1 / self.herfindahl if self.herfindahl else None
