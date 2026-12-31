"""The JSON API behind the web UI in frontend/ (Flask application factory)."""

from collections.abc import Callable
from datetime import date

from flask import Flask

from draupnir.models.correlation import Correlation
from draupnir.models.fund import FundHoldings, FundProfile, FundSummary
from draupnir.models.graham import ListingHistory
from draupnir.models.portfolio import Backtest, FundBreakdown, Portfolio, PortfolioReport
from draupnir.models.search import SearchHit
from draupnir.services.graham import AaaYieldLookup, WarrantLookup
from draupnir.services.graham_finder import GrahamFinder
from draupnir.services.peers import IndustryMedians
from draupnir.services.storage import CompanyStore, Store
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup, QuoteLookup

ListingLookup = Callable[[str], ListingHistory]
"""ticker -> Yahoo trading record; AnalysisError when Yahoo has none."""

IndustryCompanies = Callable[[str], tuple[str, tuple[tuple[str, float], ...]]]
"""ticker -> (its industry, that industry's largest companies as (ticker, market weight)); AnalysisError when none."""

FundProfileLookup = Callable[[str], FundProfile]
"""ticker -> Yahoo's profile of a fund; AnalysisError when Yahoo has none."""

PortfolioAnalysis = Callable[[Portfolio, date], PortfolioReport]
"""(portfolio, day) -> its concentration and risk as held on that day (services/portfolio.analyze with prices wired in)."""

FundBreakdownLookup = Callable[[str, FundSummary], FundBreakdown]
"""(ticker, its holdings summarized) -> the fund by sector and industry (services/portfolio.fund_breakdown, wired)."""

FundRisk = Callable[[str, date], Backtest]
"""(ticker, day) -> the fund's risk and return up to that day (services/portfolio.fund_backtest, wired)."""

CorrelationLookup = Callable[[str, str, date], Correlation]
"""(ticker, other ticker, day) -> their correlation up to that day (services/market.correlation with prices wired in)."""

Search = Callable[[str], list[SearchHit]]
"""text -> stocks and ETFs matching it, best first (services/search.find with SEC's and Yahoo's lists wired in)."""

MAX_UPLOAD_BYTES = 1024 * 1024   # a positions export is a few kilobytes

TickerList = Callable[[], list[dict]]
"""() -> every ticker SEC lists, as {"ticker", "name"} dicts."""


def create_app(companies: CompanyStore, price: PriceLookup, quote: QuoteLookup, listing: ListingLookup,
               tickers: TickerList, industry: IndustryMedians | None = None,
               warrant_price: WarrantLookup | None = None,
               industry_companies: IndustryCompanies | None = None,
               consensus: ConsensusLookup | None = None, capm: CapmLookup | None = None,
               aaa_yield: AaaYieldLookup | None = None, funds: Store[FundHoldings | None] | None = None,
               fund_profile: FundProfileLookup | None = None,
               portfolio: PortfolioAnalysis | None = None, search: Search | None = None,
               fund_breakdown: FundBreakdownLookup | None = None, fund_risk: FundRisk | None = None,
               correlation: CorrelationLookup | None = None, graham_finder: GrahamFinder | None = None) -> Flask:
    """`companies` holds company data in memory and fetches it from SEC on demand; `price` (close on
    a date), `quote` (latest price) and `listing` (trading record) come from Yahoo; `tickers` lists
    SEC's tickers; `industry` gives the ratios page its industry medians (none when not given);
    `warrant_price` prices listed warrants for Graham's warrant adjustment (no adjustment when not given);
    `industry_companies` gives the financial summary each ticker's related company (none when not given);
    `consensus` gives the valuation models analysts' expected growth (history / defaults when not given);
    `capm` gives beta and the risk-free rate for the ratios page and the DCF's discount rate (none / 9%);
    `aaa_yield` gives the Graham page's growth formula its bond yield (no growth-formula value when not given);
    `funds` holds funds' (ETFs') N-PORT holdings and `fund_profile` gives Yahoo's fund profile (no fund page when not given);
    `portfolio` analyzes an uploaded positions export (no portfolio page when not given);
    `search` finds stocks and ETFs by ticker or name (no search when not given);
    `fund_breakdown` and `fund_risk` give the fund pages of those names (each says so when not given);
    `correlation` compares two securities' returns (says so when not given);
    `graham_finder` searches every listed company for Graham's grades (says so when not given)."""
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
    app.config["DRAUPNIR_PORTFOLIO"] = portfolio
    app.config["DRAUPNIR_SEARCH"] = search
    app.config["DRAUPNIR_FUND_BREAKDOWN"] = fund_breakdown
    app.config["DRAUPNIR_FUND_RISK"] = fund_risk
    app.config["DRAUPNIR_CORRELATION"] = correlation
    app.config["DRAUPNIR_GRAHAM_FINDER"] = graham_finder
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

    from draupnir.api.endpoints import api

    app.register_blueprint(api)
    return app
