"""Localhost web UI and HTTP API (Flask application factory)."""

from collections.abc import Callable

from flask import Flask

from draupnir.models.fund import FundHoldings, FundProfile
from draupnir.models.graham import ListingHistory
from draupnir.services.graham import AaaYieldLookup, WarrantLookup
from draupnir.services.peers import IndustryMedians
from draupnir.services.storage import CompanyStore, Store
from draupnir.services.valuation import CapmLookup, ConsensusLookup, PriceLookup, QuoteLookup

ListingLookup = Callable[[str], ListingHistory]
"""ticker -> Yahoo trading record; AnalysisError when Yahoo has none."""

IndustryCompanies = Callable[[str], tuple[str, tuple[tuple[str, float], ...]]]
"""ticker -> (its industry, that industry's largest companies as (ticker, market weight)); AnalysisError when none."""

FundProfileLookup = Callable[[str], FundProfile]
"""ticker -> Yahoo's profile of a fund; AnalysisError when Yahoo has none."""

TickerList = Callable[[], list[dict]]
"""() -> every ticker SEC lists, as {"ticker", "name"} dicts."""


def create_app(companies: CompanyStore, price: PriceLookup, quote: QuoteLookup, listing: ListingLookup,
               tickers: TickerList, industry: IndustryMedians | None = None,
               warrant_price: WarrantLookup | None = None,
               industry_companies: IndustryCompanies | None = None,
               consensus: ConsensusLookup | None = None, capm: CapmLookup | None = None,
               aaa_yield: AaaYieldLookup | None = None, funds: Store[FundHoldings | None] | None = None,
               fund_profile: FundProfileLookup | None = None) -> Flask:
    """`companies` holds company data in memory and fetches it from SEC on demand; `price` (close on
    a date), `quote` (latest price) and `listing` (trading record) come from Yahoo; `tickers` lists
    SEC's tickers; `industry` gives the ratios page its industry medians (none when not given);
    `warrant_price` prices listed warrants for Graham's warrant adjustment (no adjustment when not given);
    `industry_companies` gives the financial summary each ticker's related company (none when not given);
    `consensus` gives the valuation models analysts' expected growth (history / defaults when not given);
    `capm` gives beta and the risk-free rate for the ratios page and the DCF's discount rate (none / 9%);
    `aaa_yield` gives the Graham page's growth formula its bond yield (no growth-formula value when not given);
    `funds` holds funds' (ETFs') N-PORT holdings and `fund_profile` gives Yahoo's fund profile (no fund page when not given)."""
    app = Flask(__name__)
    app.config["DRAUPNIR_COMPANIES"] = companies
    app.config["DRAUPNIR_PRICE"] = price
    app.config["DRAUPNIR_QUOTE"] = quote
    app.config["DRAUPNIR_LISTING"] = listing
    app.config["DRAUPNIR_TICKERS"] = tickers
    app.config["DRAUPNIR_INDUSTRY"] = industry
    app.config["DRAUPNIR_WARRANT_PRICE"] = warrant_price
    app.config["DRAUPNIR_INDUSTRY_COMPANIES"] = industry_companies
    app.config["DRAUPNIR_CONSENSUS"] = consensus
    app.config["DRAUPNIR_CAPM"] = capm
    app.config["DRAUPNIR_AAA_YIELD"] = aaa_yield
    app.config["DRAUPNIR_FUNDS"] = funds
    app.config["DRAUPNIR_FUND_PROFILE"] = fund_profile

    from draupnir.api.routes import bp

    app.register_blueprint(bp)
    return app
