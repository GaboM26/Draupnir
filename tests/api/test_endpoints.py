"""The JSON API under /api: the same pages as data."""

import io
from dataclasses import dataclass
from datetime import date
from enum import Enum

import numpy as np
import pandas as pd
import pytest

from draupnir.api import create_app, serializers
from draupnir.models.errors import AnalysisError
from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.models.graham import ListingHistory
from draupnir.models.ratios import READY, IndustryComparison
from draupnir.models.search import STOCK, SearchHit
from draupnir.services import storage
from tests.api.test_app import CAPM, COMPANY, FINANCIALS, _ratios_app, client, fund_client  # noqa: F401 (fixtures)


@dataclass(frozen=True)
class _Example:
    class Color(Enum):
        RED = "Red"

    day: date
    amount: float
    count: np.int64
    color: Color
    pairs: tuple[tuple[str, float], ...]

    @property
    def double(self) -> float:
        return self.amount * 2


def test_to_json_gives_fields_and_properties():
    data = serializers.to_json(_Example(date(2026, 1, 2), 1.5, np.int64(3), _Example.Color.RED, (("a", 0.5),)))
    assert data == {"day": "2026-01-02", "amount": 1.5, "count": 3, "color": "Red", "pairs": [["a", 0.5]],
                    "double": 3.0}
    assert serializers.to_json({"x": float("nan"), "y": float("inf"), "z": pd.NA}) == {"x": None, "y": None, "z": None}
    assert serializers.to_json({1991: 1.0, "x": np.datetime64("2026-01-02")}) == {"1991": 1.0, "x": "2026-01-02T00:00:00"}
    with pytest.raises(TypeError):
        serializers.to_json(object())
    with pytest.raises(TypeError):
        serializers.to_json({(1, 2): 1.0})


def test_tickers(client):
    assert client.get("/api/tickers").get_json() == [{"ticker": "abc", "name": "ABC CORP"}]


def test_statements(client):
    data = client.get("/api/statements?ticker=ABC").get_json()        # blank period: the latest loaded
    assert data["fiscal_period"] == "2010Q2" and data["period_end"] == "2010-06-30"
    assert data["company"]["name"] == "ABC CORP" and data["quote"] == {"price": 60.0, "date": "2026-11-30"}
    assert data["consensus"] == {"error": "no analyst estimates on this server"}
    assert [row["tag_renamed"] for row in data["tables"]["BS"]] == [
        "Cash And Cash Equivalents", "Long-Term Debt (Non-current)", "Shares Outstanding"]
    assert data["tables"]["IS"] == [] and "cik_id" not in data["tables"]["BS"][0]
    csv = client.get("/api/statements/csv?ticker=abc&period=2010Q2")
    assert csv.mimetype == "text/csv" and "abc_2010Q2.csv" in csv.headers["Content-Disposition"]


def test_errors_are_json(client):
    missing = client.get("/api/statements?ticker=abc&period=2010Q3")
    assert missing.status_code == 404 and missing.get_json() == {"error": "No statements loaded for abc in 2010Q3."}
    assert client.get("/api/statements?ticker=zzz").status_code == 404
    blank = client.get("/api/statements")
    assert blank.status_code == 400 and blank.get_json() == {"error": "Give a ticker."}
    unknown = client.get("/api/nothing")
    assert unknown.status_code == 404 and "error" in unknown.get_json()
    wrong = client.post("/api/tickers")
    assert wrong.status_code == 405 and wrong.get_json()["error"] and "GET" in wrong.headers["Allow"]
    assert client.get("/api").get_json()["error"]
    assert client.get("/nothing").mimetype == "text/html"                      # pages keep Flask's error page


def test_a_crash_is_a_json_500(client):
    client.application.testing = False
    client.application.config["DRAUPNIR_TICKERS"] = lambda: 1 / 0
    crash = client.get("/api/tickers")
    assert crash.status_code == 500 and crash.get_json() == {"error": "Internal server error."}


def test_fund_ticker_is_named(fund_client):
    data = fund_client.get("/api/ratios?ticker=etf")
    assert data.status_code == 404 and data.get_json()["fund_ticker"] == "etf"


def test_valuation(client):
    model = client.get("/api/valuation/dcf").get_json()
    assert model["model"]["name"] == "dcf" and "growth" in model["model"]["params"] and "result" not in model
    data = client.get("/api/valuation/dcf?ticker=abc&years=2&growth=0.1&decline=0.5&discount=0.1&terminal_growth=0").get_json()
    assert data["result"]["intrinsic_value"] == pytest.approx(94.0) and data["result"]["fiscal_period"] == "2010Q2"
    assert data["result"]["verdict"] == "Undervalued by 88.00%."                # a property, serialized
    assert data["quote"]["verdict"] == "Undervalued by 56.67%."
    assert data["result"]["steps"][0]["shown_value"] is not None
    bad = client.get("/api/valuation/dcf?ticker=abc&growth=lots")
    assert bad.status_code == 422 and "growth must be a number" in bad.get_json()["error"]
    assert client.get("/api/valuation/nope").status_code == 404


def test_graham():
    from tests.services.test_graham import AAA, _company

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _company())), price=lambda ticker, day: 50.0,
                     quote=lambda ticker: (30.0, date(2026, 12, 2)), listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], aaa_yield=AAA)
    client = app.test_client()
    data = client.get("/api/graham?ticker=abc").get_json()
    ms = data["rating"]["margin_of_safety"]
    assert ms["margin"] == pytest.approx(0.08) and ms["target_price"] == pytest.approx(39.0)
    assert ms["target_gap"] == pytest.approx(1 - 30 / 39) and ms["target_margin"] == 0.05
    assert data["rating"]["grade"] and data["rating"]["defensive"]["quality"][0]["outcome"] in (
        "Pass", "Fail", "Not enough data", "Not applicable")
    assert client.get("/api/graham?ticker=abc&margin=past5").get_json()["rating"]["margin_of_safety"]["basis"] == "past5"
    assert client.get("/api/graham?ticker=abc&margin=projected").status_code == 404


def test_graham_target_as_a_quoted_price():
    from tests.services.test_graham import AAA, _company, _listed, _with_warrants

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _with_warrants(_company()))),
                     price=lambda ticker, day: 50.0, quote=lambda ticker: (24.5, date(2026, 12, 2)),
                     listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}), tickers=lambda: [], aaa_yield=AAA,
                     warrant_price=_listed())
    rating = app.test_client().get("/api/graham?ticker=abc").get_json()["rating"]
    assert rating["target_quoted_price"] == pytest.approx(20.20)                  # 39.00 - 18.80 of warrants
    assert rating["listing"]["dividends_by_year"] == {}


def test_ratios(client):
    data = client.get("/api/ratios?ticker=abc").get_json()
    ratios = {r["name"]: r for group in data["report"]["groups"] for r in group["ratios"]}
    assert ratios["FCF yield"]["meets"] is True and data["report"]["standard"] == "modern"
    assert data["company"]["sector"] == "Information Technology"
    assert client.get("/api/ratios?ticker=abc&standard=graham").get_json()["report"]["standard"] == "graham"


def test_fund(fund_client):
    data = fund_client.get("/api/fund?ticker=etf").get_json()
    assert data["kind"] == "stock" and data["premium"] == pytest.approx(0.01)
    assert "holdings" not in data["holdings"] and "holdings" not in data["summary"]   # the full list is left out
    assert data["summary"]["largest"][0]["ticker"] == "AAPL" and data["profile"]["multiples"][0] == ["P/E", 22.1]
    assert data["capm"]["beta"]["raw"] == 0.12 and data["holdings"]["report_date"] == "2026-09-30"
    bond = fund_client.get("/api/fund?ticker=bond").get_json()
    assert bond["kind"] == "bond" and bond["bond"]["duration_source"] == "fund" and bond["expected"] is not None
    gld = fund_client.get("/api/fund?ticker=gld").get_json()
    assert gld["kind"] == "other" and gld["holdings"] is None and gld["summary"] is None
    assert fund_client.get("/api/fund?ticker=abc").status_code == 404


def test_portfolio():
    from tests.services.test_portfolio import EXPORT, _closes

    from draupnir.services import portfolio

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda t, d: 1.0,
                     quote=lambda t: (1.0, date(2025, 12, 31)), listing=lambda t: None,
                     tickers=lambda: [{"ticker": "aaa", "name": "AAA"}, {"ticker": "brk-b", "name": "BERKSHIRE"}],
                     portfolio=lambda held, day: portfolio.analyze(held, date(2025, 12, 31), _closes))
    client = app.test_client()
    export = EXPORT.replace("BRKB,BERKSHIRE HATHAWAY INC COM USD0.0033 CLASS B", "BBB,BBB CORP")
    page = client.post("/api/portfolio", data={"positions": (io.BytesIO(export.encode()), "positions.csv")},
                       content_type="multipart/form-data")
    data = page.get_json()
    assert page.status_code == 200 and data["filename"] == "positions.csv"
    report = data["report"]
    assert report["portfolio"]["value"] == pytest.approx(10_000) and report["effective_positions"] is not None
    assert report["backtest"]["portfolio_metrics"]["r_squared"] is not None
    cash = next(h for h in report["holdings"] if h["position"]["is_cash"])
    assert cash["beta"] is None and all(h["beta"] is None or isinstance(h["beta"], dict) for h in report["holdings"])
    bad = client.post("/api/portfolio", data={}, content_type="multipart/form-data")
    assert bad.status_code == 422 and bad.get_json()["error"].startswith("Choose a positions export")
    big = client.post("/api/portfolio", data={"positions": (io.BytesIO(b"x" * (2 * 1024 * 1024)), "big.csv")},
                      content_type="multipart/form-data")
    assert big.status_code == 413 and "too large" in big.get_json()["error"]


def test_financial_summary():
    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10.0))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))

    def fetch(ticker):
        if ticker != "abc":
            raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
        return COMPANY, rows

    app = create_app(storage.CompanyStore(fetch), price=lambda t, d: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: None, tickers=lambda: [])
    client = app.test_client()
    data = client.get("/api/financial_summary?tickers=abc zzz").get_json()
    assert [s["ticker"] for s in data["summaries"]] == ["abc"] and "ZZZ is not in SEC" in data["errors"][0]
    row = next(i for i, row in enumerate(data["rows"]) if row["label"] == "Price/earnings")
    assert data["summaries"][0]["figures"][row]["value"] == pytest.approx(30.0)      # 60 / 2.0
    assert client.get("/api/financial_summary?tickers=zzz").status_code == 404
    assert client.get("/api/financial_summary").status_code == 400


def test_company(client, fund_client):
    data = client.get("/api/company?ticker=ABC").get_json()
    assert data["company"]["name"] == "ABC CORP" and data["latest_period"] == "2010Q2"
    assert data["quote"] == {"price": 60.0, "date": "2026-11-30"} and data["ticker"] == "abc"
    assert fund_client.get("/api/company?ticker=etf").get_json()["fund_ticker"] == "etf"
    assert client.get("/api/company?ticker=zzz").status_code == 404


def test_search(client):
    assert client.get("/api/search?q=abc").status_code == 404                  # not wired in: says so
    client.application.config["DRAUPNIR_SEARCH"] = lambda text: [SearchHit("abc", f"found {text}", STOCK)]
    assert client.get("/api/search?q= abc ").get_json() == [{"ticker": "abc", "name": "found abc", "kind": "stock"}]


def test_industry_medians_are_their_own_request():
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"FCF yield": (0.05, 3)})
    client = _ratios_app(comparison)
    data = client.get("/api/industry?ticker=abc").get_json()
    assert data["state"] == "ready" and data["medians"] == {"FCF yield": [0.05, 3]}
    assert client.get("/api/ratios?ticker=abc").get_json()["report"]["industry"] is None


def test_industry_without_medians(client):
    assert client.get("/api/industry?ticker=abc").get_json()["state"] == "unavailable"
    assert client.get("/api/industry?ticker=zzz").status_code == 404


def test_financials_comparison(client):
    refused = client.get("/api/financials?ticker=abc")
    assert refused.status_code == 404 and "not in the Financials sector" in refused.get_json()["error"]
    assert client.get("/api/financials/peers?ticker=abc").status_code == 404

    bank = create_app(storage.CompanyStore(lambda ticker: ({**COMPANY, "sector": "Financials"}, FINANCIALS)),
                      price=lambda ticker, day: 50.0, quote=lambda ticker: (60.0, date(2026, 11, 30)),
                      listing=lambda ticker: None, tickers=lambda: []).test_client()
    data = bank.get("/api/financials?ticker=jpm").get_json()
    assert data["fiscal_period"] == "2010Q2" and data["period_end"] == "2010-06-30"
    assert [g["name"] for g in data["groups"]] == ["Financials"]
    assert [r["name"] for r in data["groups"][0]["ratios"]] == [
        "Leverage", "ROA", "ROE", "Loan loss provision", "Provision / loans"]
    assert bank.get("/api/financials/peers?ticker=jpm").get_json() == {
        "name": "Large US financial companies", "tickers": ["c", "bac", "wfc", "axp", "v"],
        "outside_median": ["v"]}


def test_financials_comparison_without_a_price():
    def no_quote(ticker):
        raise AnalysisError("Yahoo Finance is down")

    bank = create_app(storage.CompanyStore(lambda ticker: ({**COMPANY, "sector": "Financials"}, FINANCIALS)),
                      price=lambda ticker, day: 50.0, quote=no_quote,
                      listing=lambda ticker: None, tickers=lambda: []).test_client()
    answer = bank.get("/api/financials?ticker=jpm")
    assert answer.status_code == 200
    assert [g["name"] for g in answer.get_json()["groups"]] == ["Financials"]


@pytest.mark.parametrize("query", ["years=51", "years=1000000", "fade=51"])
def test_projection_length_is_limited(client, query):
    answer = client.get(f"/api/valuation/dcf?ticker=abc&{query}")
    assert answer.status_code < 500 and "at most 50" in answer.get_json()["error"]
