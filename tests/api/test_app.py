from datetime import date

import pandas as pd
import pytest

from draupnir.api import create_app
from draupnir.models.errors import AnalysisError
from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.models.graham import ListingHistory
from draupnir.services import storage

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


def test_index_renders(client):
    assert b"Draupnir" in client.get("/").data


def test_statement_pages(client):
    page = client.get("/data_query/abc_2010Q2")
    assert page.status_code == 200 and b"ABC CORP" in page.data and b"Shares Outstanding" in page.data
    assert b"$60.00" in page.data and b"2026-11-30" in page.data
    data = client.get("/REST/abc_2010Q2").get_json()
    assert data["request_summary"]["address"] == "1 Main St, Town, NY US 10001"
    assert data["financials"]["value"] == [50.0, 30.0, 100.0, 20.0, 10.0]
    csv = client.get("/data_query/download_csv/abc_2010Q2")
    assert csv.mimetype == "text/csv" and csv.data.decode().startswith("tag_sec,")


def test_missing_data_is_a_message_not_a_crash(client):
    page = client.get("/data_query/abc_2010Q3")
    assert page.status_code == 404 and b"No statements loaded for abc in 2010Q3" in page.data
    page = client.get("/data_query/zzz_2010Q2")
    assert page.status_code == 404 and b"ZZZ is not in SEC" in page.data
    assert client.get("/REST/zzz_2010Q2").status_code == 404
    assert client.get("/data_query/abc_2010-2").status_code == 404


def test_valuation_page(client):
    assert client.get("/valuation/dcf").status_code == 200
    page = client.get("/valuation/dcf?ticker=ABC&period=2010Q2&years=2&growth=0.1&decline=0.5&discount=0.1&terminal_growth=0")
    assert page.status_code == 200 and b"94.00" in page.data and b"Undervalued by 88.00%" in page.data
    assert b"$60.00" in page.data and b"Undervalued by 56.67%" in page.data   # verdict at today's price
    assert b"millions of USD" in page.data
    bad = client.get("/valuation/dcf?ticker=abc&period=2010Q2&growth=lots")
    assert bad.status_code == 422 and b"growth must be a number" in bad.data
    failed = client.get("/valuation/dcf?ticker=abc&years=2&growth=0.1&decline=0.5&discount=0.1&terminal_growth=0.2")
    assert failed.status_code == 422 and b'name="period" value="2010Q2"' in failed.data   # blank period filled in
    assert client.get("/valuation/nope").status_code == 404


@pytest.mark.parametrize("path", ["/ticker_search", "/data_manual", "/compounding_interest"])
def test_static_pages(client, path):
    assert client.get(path).status_code == 200


def test_graham_page(client):
    assert client.get("/graham").status_code == 200
    page = client.get("/graham?ticker=abc")
    assert page.status_code == 404 and b"annual" in page.data   # fixture has quarterly rows only
    assert client.get("/graham?ticker=zzz").status_code == 404


def test_blank_period_means_latest_loaded(client):
    page = client.get("/?ticker=ABC&period=")
    assert page.status_code == 302 and page.headers["Location"].endswith("/data_query/abc_2010Q2")
    assert client.get("/?ticker=zzz").status_code == 404
    page = client.get("/valuation/dcf?ticker=abc&years=2&growth=0.1&decline=0.5&discount=0.1&terminal_growth=0")
    assert page.status_code == 200 and b"2010Q2" in page.data and b"94.00" in page.data


def test_ratios_page(client):
    assert client.get("/ratios").status_code == 200
    page = client.get("/ratios?ticker=abc")
    assert page.status_code == 200
    assert b"FCF yield" in page.data and b"at least 5%" in page.data and b"Meets" in page.data   # 80 / 600 = 13.3%
    assert b"Information Technology \xc2\xb7 Electronic Computers" in page.data
    assert client.get("/ratios?ticker=zzz").status_code == 404


def test_ratios_graham_evaluation(client):
    page = client.get("/ratios?ticker=abc&standard=graham")
    assert page.status_code == 200 and b"Not a Graham measure" in page.data and b"Full Graham rating" in page.data
    assert b"Graham evaluation</button>" in client.get("/ratios").data
    assert client.get("/ratios?ticker=abc&standard=lynch").status_code == 404


class FakeIndustry:
    def __init__(self, comparison):
        self.comparison = comparison

    def lookup(self, ticker):
        return self.comparison

    def wait(self, ticker, timeout):
        return self.comparison


def _ratios_app(comparison):
    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None,
                     tickers=lambda: [], industry=FakeIndustry(comparison))
    return app.test_client()


def test_ratios_page_shows_industry_medians():
    from draupnir.models.ratios import IndustryComparison, READY
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"FCF yield": (0.05, 3)})
    page = _ratios_app(comparison).get("/ratios?ticker=abc").data
    assert b"Industry median" in page and b"Widgets" in page and b"DEF, GHI, JKL" in page
    assert b"5.0%" in page and b"3 peers" in page


def test_ratios_page_refreshes_while_industry_loads():
    from draupnir.models.ratios import IndustryComparison, LOADING
    page = _ratios_app(IndustryComparison(LOADING, "Widgets", message="Loading Widgets: 4 companies")).get("/ratios?ticker=abc").data
    assert b'http-equiv="refresh"' in page and b"Loading Widgets" in page


def test_graham_ratios_show_the_warrant_adjusted_price():
    # 2 warrants at $5 = $10 over 10 shares: $1 a share on top of the $60 quote.
    warrants = pd.DataFrame([{"stmt": "BS", "tag_renamed": "Warrants Outstanding", "value": 2.0, "fy": "2010",
                              "fq": "Q2", "qtrs": "0", "data_date": "20100630"}])
    rows = pd.concat([FINANCIALS, warrants]).reindex(columns=list(FINANCIAL_COLUMNS))
    app = create_app(storage.CompanyStore(lambda t: (COMPANY, rows)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None, tickers=lambda: [],
                     warrant_price=lambda t: ("ABCW", 5.0, date(2026, 11, 30)))
    page = app.test_client().get("/ratios?ticker=abc&standard=graham").data.decode()
    assert "Warrant-adjusted price (Graham)" in page and "$61.00" in page and "ABCW at $5.00" in page
    assert "Warrant-adjusted" not in app.test_client().get("/ratios?ticker=abc").data.decode()


def test_financial_summary_page():
    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("IS", "Total Revenue", 500.0),
                                           ("BS", "Shares Outstanding", 10.0),
                                           ("BS", "Total Stockholders' Equity", 100.0))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))
    app = create_app(storage.CompanyStore(lambda t: (COMPANY, rows) if t == "abc" else (_ for _ in ()).throw(
                         AnalysisError(f"{t.upper()} is not in SEC's ticker list."))),
                     price=lambda ticker, day: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: None, tickers=lambda: [])
    client = app.test_client()
    assert client.get("/financial_summary").status_code == 200
    page = client.get("/financial_summary?tickers=abc zzz")
    text = page.data.decode()
    assert page.status_code == 200 and "Price/earnings" in text and "30.0x" in text   # 60 / 2.0
    assert "Total capitalization at market" in text and "ZZZ is not in SEC" in text
    assert client.get("/financial_summary?tickers=zzz").status_code == 404


def test_financial_summary_sets_each_ticker_beside_its_related_company():
    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10.0))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))
    names = {"ko": "COCA COLA CO", "pep": "PEPSICO INC"}
    app = create_app(storage.CompanyStore(lambda t: ({**COMPANY, "ticker": t, "name": names[t]}, rows)),
                     price=lambda ticker, day: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: None, tickers=lambda: [],
                     industry_companies=lambda t: ("Beverages", (("ko", 0.5), ("pep", 0.25), ("mnst", 0.1))))
    text = app.test_client().get("/financial_summary?tickers=ko").data.decode()
    assert "COCA COLA CO" in text and "PEPSICO INC" in text and "closest in size to KO in Beverages" in text
    assert "Preferred stock" in text and "none reported" in text


def test_financial_summary_compares_against_a_chosen_company():
    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10.0))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))
    names = {"ko": "COCA COLA CO", "pep": "PEPSICO INC", "kdp": "KEURIG DR PEPPER INC"}
    app = create_app(storage.CompanyStore(lambda t: ({**COMPANY, "ticker": t, "name": names[t]}, rows)),
                     price=lambda ticker, day: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: None, tickers=lambda: [],
                     industry_companies=lambda t: ("Beverages", (("ko", 0.5), ("pep", 0.25), ("kdp", 0.1))))
    text = app.test_client().get("/financial_summary?tickers=ko&compare=kdp").data.decode()
    assert "KEURIG DR PEPPER INC" in text and "chosen for comparison" in text
    assert "PEPSICO INC" not in text                              # the chosen company replaces the related one
    assert 'name="compare" value="kdp"' in text


def test_navigation_keeps_the_loaded_company(client):
    assert b'href="/graham"' in client.get("/").data                      # nothing loaded yet
    client.get("/data_query/abc_2010Q2")
    page = client.get("/data_manual").data                                  # a page without a company
    assert b'href="/valuation/dcf?ticker=abc&amp;period=2010Q2"' in page
    assert b'href="/ratios?ticker=abc"' in page and b'href="/financial_summary?tickers=abc"' in page
    client.get("/data_query/zzz_2010Q2")                                    # a failed page is not remembered
    assert b'href="/graham?ticker=abc"' in client.get("/data_manual").data


def test_new_company_without_period_forgets_the_old_period(client):
    client.get("/data_query/abc_2010Q2")
    client.get("/financial_summary?tickers=")                               # no company: keeps both
    assert client.get_cookie("draupnir_period").value == "2010Q2"
    client.set_cookie("draupnir_ticker", "xyz")                              # as if another company was loaded
    assert client.get("/ratios?ticker=abc").status_code == 200
    assert client.get_cookie("draupnir_ticker").value == "abc" and client.get_cookie("draupnir_period") is None


def test_consensus_on_statements_summary_and_ratios_pages():
    from draupnir.models.valuation import EpsConsensus

    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10.0))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))

    def fetch(ticker):
        return COMPANY, rows

    def consensus(ticker):
        if ticker != "abc":
            raise AnalysisError("Yahoo Finance has no analyst EPS estimates for ZZZ.")
        return EpsConsensus(last_year_eps=4.0, next_year_eps=4.84, analysts=12, this_year_eps=4.4)

    app = create_app(storage.CompanyStore(fetch), price=lambda t, d: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: ListingHistory(date(1990, 3, 1), {}), tickers=lambda: [], consensus=consensus)
    page = app.test_client().get("/data_query/abc_2010Q2").data.decode()
    assert "12 analysts" in page and "$4.40" in page and "$4.84" in page
    assert "10.00%" in page and "12.4" in page                          # (4.84 / 4)^(1/2) - 1; 60 / 4.84
    page = app.test_client().get("/data_query/zzz_2010Q2").data.decode()
    assert "not available (Yahoo Finance has no analyst EPS estimates for ZZZ.)" in page
    page = app.test_client().get("/financial_summary?tickers=abc").data.decode()
    assert "Analysts&#39; consensus (Yahoo Finance)" in page and "Expected EPS growth" in page and "10.0%" in page
    page = app.test_client().get("/ratios?ticker=abc").data.decode()
    assert "12 analysts" in page and "10.00%" in page


def test_beta_on_ratios_page_and_capm_discount_in_dcf():
    from draupnir.models.valuation import Beta, CapmInputs
    days = []

    def capm(ticker, day):
        days.append(day)
        return CapmInputs(Beta(1.3, 1.2, 60, date(2005, 7, 31), day, "SPY"), 0.04, day)

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None, tickers=lambda: [], capm=capm)
    client = app.test_client()
    page = client.get("/ratios?ticker=abc").data.decode()
    assert "Market risk" in page and "Adjusted beta" in page and "1.20" in page and "10.0%" in page   # 0.04 + 1.2 x 0.05
    page = client.get("/valuation/dcf?ticker=abc").data.decode()
    assert "Beta (adjusted)" in page and "CAPM cost of equity" in page and 'placeholder="CAPM"' in page
    assert days == [date(2026, 11, 30), date(2010, 6, 30)]     # ratios: today; DCF: the period end


def test_valuation_page_shows_warnings(client):
    page = client.get("/valuation/dcf?ticker=abc").data.decode()
    assert "Read this value with care" in page and "Cost of equity assumed at 9%" in page


def test_graham_page_shows_the_growth_formula():
    from tests.services.test_graham import AAA, _company

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _company())), price=lambda ticker, day: 50.0,
                     quote=lambda ticker: (30.0, date(2026, 12, 2)), listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], aaa_yield=AAA)
    page = app.test_client().get("/graham?ticker=abc").data.decode()
    assert "Growth formula (1974)" in page and "$77.48" in page and "Undervalued by 158.27%" in page


def test_graham_page_margin_of_safety_options():
    from tests.services.test_graham import AAA, _company

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _company())), price=lambda ticker, day: 50.0,
                     quote=lambda ticker: (30.0, date(2026, 12, 2)), listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], aaa_yield=AAA)
    client = app.test_client()
    page = client.get("/graham?ticker=abc").data.decode()
    assert "+8.00 points a year" in page and 'value="past10" checked' in page      # (3.9 / 30 - 5%), Graham's default
    assert "Price for Graham's margin of safety: $39.00" in page and "P/E 10.0" in page   # 3.9 / (5% + 5%)
    assert " ".join(page.split()).count("Today's price is 23.1% below it.") == 1        # 30 vs 39
    five = client.get("/graham?ticker=abc&margin=past5").data.decode()
    assert "+9.67 points a year" in five and 'value="past5" checked' in five        # 4.4 / 30 - 5%
    other = client.get("/graham?ticker=abc&margin=projected")
    assert other.status_code == 404 and b"basis must be one of past10, past5" in other.data


def _graham_page(quote, financials=None, warrant_price=None):
    from tests.services.test_graham import AAA, _company

    rows = _company() if financials is None else financials

    def today(ticker):
        if quote is None:
            raise AnalysisError("No price today for ABC on Yahoo Finance.")
        return quote, date(2026, 12, 2)

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, rows)), price=lambda ticker, day: 50.0,
                     quote=today, listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], aaa_yield=AAA, warrant_price=warrant_price)
    return " ".join(app.test_client().get("/graham?ticker=abc").data.decode().split())


def test_graham_page_target_price_above_at_and_with_warrants():
    from tests.services.test_graham import _company, _listed, _with_warrants

    assert "Today's price is 28.2% above it." in _graham_page(50.0)                  # 50 vs 39
    assert "Today's price is at it." in _graham_page(39.0)
    page = _graham_page(24.50, _with_warrants(_company()), _listed())               # adjusted 43.30 = 24.50 + 18.80
    assert "Today's warrant-adjusted price is 11.0% above it." in page
    assert "As a quoted price: $20.20 (less $18.80 of warrants per share at today's warrant value)." in page
    dear = _graham_page(24.50, _with_warrants(_company()), _listed(50.0))           # 47.00 of warrants per share
    assert "No quoted price leaves the margin: the warrants alone are worth $47.00 per share" in dear
    assert "As a quoted price" not in dear


def test_graham_page_target_price_without_a_price_or_a_warrant_value():
    from tests.services.test_graham import _company, _unlisted, _with_warrants

    page = _graham_page(None)
    assert "not measurable: No price today." in page and "Price for Graham's margin of safety: $39.00" in page
    assert "Today's price" not in page
    unvalued = _graham_page(24.50, _with_warrants(_company()), _unlisted)
    assert "Today's price is 37.2% below it." in unvalued                         # 24.50 vs 39, quoted price
    assert "warrant-adjusted" not in unvalued and "As a quoted price" not in unvalued


from draupnir.models.errors import FundTickerError
from draupnir.models.fund import FundHoldings, FundProfile, Holding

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
                     fund_profile=lambda ticker: FUND_PROFILES[ticker], capm=lambda ticker, day: CAPM)
    return app.test_client()


def test_fund_page(fund_client):
    assert fund_client.get("/fund").status_code == 200
    page = fund_client.get("/fund?ticker=ETF")
    assert page.status_code == 200
    for text in (b"Example 500 ETF (ETF)", b"Large Blend", b"0.09% a year", b"1.00% above NAV", "P/E 22.1x · P/B 4.9x · P/S 3.4x · P/CF n/a".encode(),
                 b"Information Technology", b"Short-term investment vehicle", b"60.00%", b"(AAPL)", b"2026-09-30"):
        assert text in page.data, text
    missing = fund_client.get("/fund?ticker=abc")
    assert missing.status_code == 404 and b"ABC is not a fund SEC lists" in missing.data


def test_bond_fund_page(fund_client):
    page = fund_client.get("/fund?ticker=bond").data.decode()
    for text in ("Example Bond ETF (BOND)", "Yield to maturity", "over the 98.0% of net assets", "Expected return (Bogle)",
                 "5.0 years", "own interest-rate risk (DV01)", "Credit quality", "BBB", "3-5 years", "US Treasury",
                 "Beta</dt><dd>0.12", "4.000%", "2031-09-30"):
        assert text in page, text
    assert "<h3>Sectors" not in page and "Holdings' multiples" not in page and "Not supported" not in page


def test_unsupported_fund_page_gives_basic_information(fund_client):
    page = fund_client.get("/fund?ticker=gld")
    body = page.data.decode()
    assert page.status_code == 200
    for text in ("Example Gold Trust (GLD)", "Not supported", "commodity or a crypto asset", "$101.00",
                 "0.40% a year", "Beta</dt><dd>0.12"):
        assert text in body, text
    assert "Largest holdings" not in body and "Yield to maturity" not in body


def test_fund_ticker_on_company_pages(fund_client):
    page = fund_client.get("/?ticker=etf")
    assert page.status_code == 302 and page.headers["Location"].endswith("/fund?ticker=etf")
    ratios = fund_client.get("/ratios?ticker=etf")
    assert ratios.status_code == 404 and b"ETF is a fund, not an operating company" in ratios.data


def test_portfolio_page(client):
    assert b"Positions export" in client.get("/portfolio").data
    missing = client.post("/portfolio", data={})
    assert missing.status_code == 422 and b"No portfolio analysis on this server" in missing.data


def test_portfolio_upload():
    import io

    from tests.services.test_portfolio import EXPORT, _closes

    from draupnir.services import portfolio

    def closes(symbol, start, end):
        if symbol == "BRK.B":
            raise AnalysisError("Yahoo Finance has no prices for BRK.B")
        return _closes(symbol, start, end)

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda t, d: 1.0,
                     quote=lambda t: (1.0, date(2025, 12, 31)), listing=lambda t: None,
                     tickers=lambda: [{"ticker": "aaa", "name": "AAA"}, {"ticker": "brk-b", "name": "BERKSHIRE"}],
                     portfolio=lambda held, day: portfolio.analyze(held, date(2025, 12, 31), closes))
    client = app.test_client()
    export = EXPORT.replace("BRKB,BERKSHIRE HATHAWAY INC COM USD0.0033 CLASS B", "BBB,BBB CORP").replace(
        "X2,IRA,Pending", "X2,IRA, -AAA270115C300,AAA JAN 15 2027 $300 CALL,1,$5.00,,$500.00,,,,,,$400.00,,Cash,\nX2,IRA,Pending")
    page = client.post("/portfolio", data={"positions": (io.BytesIO(export.encode("utf-8")), "positions.csv")},
                       content_type="multipart/form-data")
    body = page.data.decode()
    assert page.status_code == 200, body
    for text in ("AAA is 60.0% of the portfolio", "Sharpe ratio", "Jensen", "Value at risk", "$10,000.00",
                 "export of 2026-12-06", "Cash", "-AAA270115C300 <small>(not included)</small>",
                 "Your gain on cost", "<h3>Backtest returns</h3>", "Total <small>(without the rows not included)</small>"):
        assert text in body, text
    bad = client.post("/portfolio", data={"positions": (io.BytesIO(b"a,b\n1,2\n"), "x.csv")},
                      content_type="multipart/form-data")
    assert bad.status_code == 422 and b"not a positions export" in bad.data
    named = client.post("/portfolio", data={"positions": (io.BytesIO(export.encode("utf-8")), "<script>x</script>.csv")},
                        content_type="multipart/form-data").data.decode()
    assert "<script>x</script>" not in named and "&lt;script&gt;" in named
    big = client.post("/portfolio", data={"positions": (io.BytesIO(b"x" * (2 * 1024 * 1024)), "big.csv")},
                      content_type="multipart/form-data")
    assert big.status_code == 413 and b"too large" in big.data
    berkshire = client.post("/portfolio", data={"positions": (io.BytesIO(EXPORT.encode("utf-8")), "p.csv")},
                            content_type="multipart/form-data").data.decode()
    assert "BRK.B" in berkshire and "Left out of the backtest" in berkshire      # _closes has no BRK.B prices
    assert berkshire.count("Risk measures (backtest)") == 1
