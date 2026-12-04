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
