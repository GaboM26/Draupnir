"""Test data and fixtures of the API tests: one small company (ABC) and three funds."""

from datetime import date

import pandas as pd
import pytest

from draupnir.api import create_app
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.models.fund import FundHoldings, FundProfile, Holding
from draupnir.models.graham import ListingHistory
from draupnir.models.portfolio import Classification
from draupnir.services import portfolio, storage
from tests.services.test_portfolio import _closes

COMPANY = {
    "cik_id": 1, "ticker": "abc", "name": "ABC CORP", "sic": 3571, "fy": 2010, "fp": "Q2",
    "sic_description": "ELECTRONIC COMPUTERS", "sector": "Information Technology",
    "bas1": "1 Main St", "cityba": "Town", "stprba": "NY", "countryba": "US", "zipba": "10001",
}
ROWS = [("BS", "Cash And Cash Equivalents", 50.0), ("BS", "Long-Term Debt (Non-current)", 30.0),
        ("CF", "Cash From Operating Activities", 100.0), ("CF", "Capital Expenditures", 20.0),
        ("BS", "Shares Outstanding", 10.0)]
FINANCIALS = pd.DataFrame([
    {"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "Q2", "qtrs": "0", "data_date": "20100630"}
    for s, n, v in ROWS
] + [  # three earlier quarters with no cash flow, so the trailing twelve months equal 2010Q2
    {"stmt": "CF", "tag_renamed": n, "value": 0.0, "fy": fy, "fq": fq, "qtrs": "0", "data_date": d}
    for n in ("Cash From Operating Activities", "Capital Expenditures")
    for fy, fq, d in (("2010", "Q1", "20100331"), ("2009", "Q4", "20091231"), ("2009", "Q3", "20090930"))
]).reindex(columns=list(FINANCIAL_COLUMNS))


@pytest.fixture
def client():
    def fetch(ticker):
        if ticker != "abc":
            raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
        return COMPANY, FINANCIALS

    def quote(ticker):
        return 60.0, date(2026, 11, 30)

    def listing(ticker):
        return ListingHistory(date(1990, 3, 1), {y: 1.0 for y in range(1991, 2011)})

    app = create_app(storage.CompanyStore(fetch), price=lambda ticker, day: 50.0, quote=quote, listing=listing,
                     tickers=lambda: [{"ticker": "abc", "name": "ABC CORP"}])
    return app.test_client()



class FakeIndustry:
    def __init__(self, comparison):
        self.comparison = comparison

    def lookup(self, ticker):
        return self.comparison

    def wait(self, ticker, timeout):
        return self.comparison


def ratios_app(comparison):
    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None,
                     tickers=lambda: [], industry=FakeIndustry(comparison))
    return app.test_client()



FUND = FundHoldings("Example 500 ETF", date(2026, 9, 30), 1000.0, (
    Holding("Apple Inc", "Apple Inc", "037833100", None, "AAPL", 2.0, "NS", 600.0, 0.6, "EC", "US"),
    Holding("Cash fund", "Cash fund", None, None, None, 400.0, "NS", 400.0, 0.4, "STIV", "US"),
), "0000-26-1", date(2026, 11, 25))


BOND_FUND = FundHoldings("Example Bond ETF", date(2026, 9, 30), 1000.0, (
    Holding("United States Treasury", "US Treasury N/B", "91282CAA9", None, None, 600.0, "PA", 600.0, 0.6, "DBT", "US",
            "UST", date(2031, 9, 30), 0.04),
    Holding("Example Corp", "Example Corp 2028", "000000AA1", None, None, 380.0, "PA", 380.0, 0.38, "DBT", "US",
            "CORP", date(2028, 3, 31), 0.06),
), "0000-26-2", date(2026, 11, 25), dv01=-0.5)
FUND_PROFILES = {
    "etf": FundProfile("Example 500 ETF", "Large Blend", "Example", 0.0009, 0.03, 2e9, 100.0, 0.012, 22.1,
                       (("Information Technology", 0.35),), pb=4.9, ps=3.4),
    "bond": FundProfile("Example Bond ETF", "Intermediate Core Bond", "Example", 0.0003, nav=100.0, pe=15.0,
                        credit_quality=(("AAA", 0.6), ("BBB", 0.4)), us_government=0.6),
    "gld": FundProfile("Example Gold Trust", "Commodities Focused", "Example", 0.004, nav=100.0),
}


def _capm_inputs():
    from draupnir.models.valuation import Beta, CapmInputs

    return CapmInputs(Beta(0.12, 0.41, 60, date(2021, 12, 31), date(2026, 12, 4), "SPY"), 0.045, date(2026, 12, 4))


CAPM = _capm_inputs()


@pytest.fixture
def fund_client():
    def fetch(ticker):
        raise FundTickerError(ticker) if ticker == "etf" else AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")

    def fund(ticker):
        if ticker == "bond":
            return BOND_FUND
        if ticker == "gld":
            return None
        if ticker != "etf":
            raise AnalysisError(f"{ticker.upper()} is not a fund SEC lists.")
        return FUND

    app = create_app(storage.CompanyStore(fetch), price=lambda ticker, day: 50.0,
                     quote=lambda ticker: (101.0, date(2026, 12, 4)), listing=lambda ticker: None,
                     tickers=lambda: [], funds=storage.Store(fund),
                     fund_profile=lambda ticker: FUND_PROFILES[ticker], capm=lambda ticker, day: CAPM,
                     fund_breakdown=lambda ticker, summary: portfolio.fund_breakdown(
                         ticker, summary, lambda t: Classification("Information Technology", "Consumer Electronics"),
                         lambda t: FUND_PROFILES["etf"]),
                     fund_risk=lambda ticker, day: portfolio.fund_backtest("AAA", date(2025, 12, 31), _closes))
    return app.test_client()

