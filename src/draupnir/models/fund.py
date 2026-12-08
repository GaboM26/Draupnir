"""Funds (ETFs): what a fund holds (SEC Form N-PORT) and its profile (Yahoo Finance)."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class FundId:
    """Where a fund's N-PORT filings are: the registrant's CIK and the fund's series. A trust with one
    fund (unit investment trusts such as SPY) has no series and files under its own CIK."""

    cik: int
    series_id: str | None = None


@dataclass(frozen=True)
class NportFiling:
    """One public N-PORT filing of a fund."""

    cik: int                        # the CIK whose folder holds it
    accession: str
    filed: date
    form: str                       # NPORT-P, or NPORT-P/A for an amendment
    report_date: date | None        # the period it reports, from SEC's filing index; None when not listed there


@dataclass(frozen=True)
class Holding:
    """One position of an N-PORT schedule of investments."""

    name: str                   # issuer
    title: str                  # the security (e.g. "Alphabet Inc Class A")
    cusip: str | None
    isin: str | None
    ticker: str | None          # only some filers give one
    balance: float              # shares (units "NS"), principal ("PA") or contracts ("NC")
    units: str
    value_usd: float
    weight: float               # fraction of the fund's net assets (0.07 = 7%); negative for short positions
    asset_category: str         # N-PORT code: EC common stock, DBT debt, STIV short-term vehicle, DE equity derivative...
    country: str | None

    @property
    def is_common_stock(self) -> bool:
        return self.asset_category == "EC"

    @property
    def asset_type(self) -> str:
        return asset_category_name(self.asset_category)

    @property
    def security(self) -> str:
        """What tells this security apart from the issuer's others: its title when that adds to the
        name, else its CUSIP (some filers title both Alphabet classes "Alphabet Inc")."""
        if self.title and self.title.lower() != self.name.lower():
            return self.title
        return f"CUSIP {self.cusip}" if self.cusip else self.title


@dataclass(frozen=True)
class FundHoldings:
    """A fund's schedule of investments as of one N-PORT report date."""

    fund_name: str
    report_date: date
    net_assets: float
    holdings: tuple[Holding, ...]
    accession: str
    filed: date | None = None


ASSET_CATEGORIES = {  # N-PORT item C.4 codes
    "EC": "Common stock", "EP": "Preferred stock", "DBT": "Debt", "STIV": "Short-term investment vehicle",
    "RA": "Repurchase agreement", "LON": "Loan", "ABS-MBS": "Mortgage-backed securities",
    "ABS-ASBS": "Asset-backed securities", "ABS-CBDO": "Collateralized debt obligations",
    "ABS-O": "Other asset-backed securities", "COMM": "Commodity", "RE": "Real estate", "SN": "Structured note",
    "DCO": "Commodity derivative", "DCR": "Credit derivative", "DE": "Equity derivative",
    "DFE": "Currency derivative", "DIR": "Interest rate derivative", "DO": "Other derivative",
}


def asset_category_name(code: str) -> str:
    return ASSET_CATEGORIES.get(code, code.title() if code else "Other")


@dataclass(frozen=True)
class FundProfile:
    """What Yahoo Finance says about a fund; None where it says nothing."""

    name: str | None = None
    category: str | None = None             # Morningstar-style category, e.g. "Large Blend"
    family: str | None = None
    expense_ratio: float | None = None      # fraction (0.000945 = 0.0945%)
    turnover: float | None = None           # fraction of holdings replaced per year
    total_assets: float | None = None       # USD
    nav: float | None = None                # latest net asset value per share
    distribution_yield: float | None = None  # fraction, trailing twelve months
    pe: float | None = None                 # the holdings' price multiples (Morningstar, via Yahoo)
    sectors: tuple[tuple[str, float], ...] = ()   # (sector, fraction of equity holdings), largest first
    pb: float | None = None
    ps: float | None = None
    pcf: float | None = None

    @property
    def multiples(self) -> tuple[tuple[str, float | None], ...]:
        return (("P/E", self.pe), ("P/B", self.pb), ("P/S", self.ps), ("P/CF", self.pcf))


@dataclass(frozen=True)
class FundSummary:
    """A fund's holdings summarized: the largest positions, mix by asset type and by country."""

    holdings: FundHoldings
    count: int
    top_ten_weight: float
    largest: tuple[Holding, ...]
    asset_mix: tuple[tuple[str, float], ...]     # (asset type, fraction of net assets), largest first
    countries: tuple[tuple[str, float], ...]     # (country code, fraction of net assets), largest first

    SHOWN = 0.0005   # mix entries below 0.05% of net assets either way are left out of displays

    @property
    def shown_asset_mix(self) -> tuple[tuple[str, float], ...]:
        return tuple(item for item in self.asset_mix if abs(item[1]) >= self.SHOWN)

    @property
    def shown_countries(self) -> tuple[tuple[str, float], ...]:
        return tuple(item for item in self.countries if abs(item[1]) >= self.SHOWN)
