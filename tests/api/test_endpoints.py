"""The JSON API under /api: the same pages as data."""

import io
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import Enum

import numpy as np
import pandas as pd
import pytest

from draupnir.api import create_app, serializers
from draupnir.models.errors import AnalysisError
from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.models.graham import ListingHistory
from draupnir.models.graham_finder import FinderReport, FinderStatus, GrahamMatch
from draupnir.models.ratios import READY, IndustryComparison
from draupnir.models.search import STOCK, SearchHit
from draupnir.services import market, storage
from tests.api.conftest import COMPANY, FINANCIALS, ratios_app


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
    data = client.get("/api/statements?ticker=ABC&basis=quarterly").get_json()     # blank period: the latest quarter
    assert data["basis"] == "quarterly" and data["period"] == "2010Q2"
    assert data["periods"] == [{"fy": "2010", "fq": "Q2", "end": "2010-06-30"}, {"fy": "2010", "fq": "Q1", "end": "2010-03-31"},
                               {"fy": "2009", "fq": "Q4", "end": "2009-12-31"}, {"fy": "2009", "fq": "Q3", "end": "2009-09-30"},
                               {"fy": "2009", "fq": "Q2", "end": None}]
    assert data["company"]["name"] == "ABC CORP" and data["quote"] == {"price": 60.0, "date": "2026-11-30"}
    assert data["consensus"] == {"error": "no analyst estimates on this server"}
    assert [row["tag_renamed"] for row in data["tables"]["BS"]] == [
        "Cash And Cash Equivalents", "Long-Term Debt (Non-current)", "Shares Outstanding"]
    assert data["tables"]["IS"] == [] and "cik_id" not in data["tables"]["BS"][0]
    assert len(data["tables"]["CF"]) == 8
    csv = client.get("/api/statements/csv?ticker=abc&basis=quarterly&period=2010Q2")
    assert csv.mimetype == "text/csv" and "abc_2010Q2_quarterly.csv" in csv.headers["Content-Disposition"]
    assert csv.get_data(as_text=True).count("\n") == 1 + 3 + 8      # header, balance sheet, cash flow of four quarters
    yearly = client.get("/api/statements?ticker=abc")                 # default: the five years to the latest 10-K
    assert yearly.status_code == 404 and yearly.get_json() == {"error": "No statements loaded for abc in the 5 years to 2009."}
    assert client.get("/api/statements?ticker=abc&basis=weekly").status_code == 400


def test_statements_by_year():
    years = pd.DataFrame([
        {"stmt": s, "tag_renamed": n, "value": v, "fy": fy, "fq": fq, "qtrs": q, "data_date": d}
        for fy, d in (("2009", "20091231"), ("2008", "20081231"))
        for s, n, v, fq, q in (("BS", "Cash And Cash Equivalents", 50.0, "FY", "4"), ("IS", "Revenue", 400.0, "FY", "4"),
                               ("IS", "Revenue", 100.0, "Q4", "0"))
    ])
    client = create_app(storage.CompanyStore(lambda t: (COMPANY, pd.concat([FINANCIALS, years]).reindex(columns=list(FINANCIAL_COLUMNS)))),
                        price=lambda t, d: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None,
                        tickers=lambda: []).test_client()
    data = client.get("/api/statements?ticker=abc").get_json()
    assert data["basis"] == "annual" and data["period"] == "2009"
    assert [(p["fy"], p["end"]) for p in data["periods"]] == [
        ("2009", "2009-12-31"), ("2008", "2008-12-31"), ("2007", None), ("2006", None), ("2005", None)]
    assert [(r["fy"], r["value"]) for r in data["tables"]["IS"]] == [("2009", 400.0), ("2008", 400.0)]   # full years only
    assert [r["fq"] for r in data["tables"]["BS"]] == ["FY", "FY"] and data["tables"]["CF"] == []
    csv = client.get("/api/statements/csv?ticker=abc&period=2009")
    assert "abc_2009_annual.csv" in csv.headers["Content-Disposition"] and csv.get_data(as_text=True).count("\n") == 1 + 4


def test_errors_are_json(client):
    missing = client.get("/api/statements?ticker=abc&basis=quarterly&period=2008Q3")
    assert missing.status_code == 404 and missing.get_json() == {"error": "No statements loaded for abc in the 5 quarters to 2008Q3."}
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


def test_fund_breakdown_is_for_stock_funds(fund_client):
    data = fund_client.get("/api/fund/breakdown?ticker=etf").get_json()
    assert data["sectors"][0]["name"] == "No sector data" and data["as_of"] == "2026-09-30"
    tech = next(s for s in data["sectors"] if s["name"] == "Information Technology")
    assert tech["industries"][0]["holdings"] == [["AAPL", 0.6]]
    for ticker in ("bond", "gld"):
        page = fund_client.get(f"/api/fund/breakdown?ticker={ticker}")
        assert page.status_code == 404 and "is not a stock fund" in page.get_json()["error"]


def test_fund_risk_is_for_every_fund(fund_client, client):
    for ticker in ("etf", "bond", "gld"):
        assert fund_client.get(f"/api/fund/risk?ticker={ticker}").get_json()["portfolio_metrics"]["volatility"] > 0
    assert fund_client.get("/api/fund/risk?ticker=abc").status_code == 404
    assert client.get("/api/fund/risk?ticker=etf").status_code == 404      # no fund data on that server


def test_correlation_of_two_tickers(client):
    prices = {"abc": _month_ends([0.01, 0.02, 0.03] * 12), "etf": _month_ends([0.01, 0.03, 0.02] * 12)}

    def closes(ticker, start, end):
        if ticker not in prices:
            raise AnalysisError(f"Yahoo Finance has no prices for {ticker.upper()}.")
        return prices[ticker]

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda t, d: 1.0,
                     quote=lambda t: (1.0, date(2025, 12, 31)), listing=lambda t: None, tickers=lambda: [],
                     correlation=lambda a, b, day: market.correlation(a, b, day, closes))
    asked = app.test_client()
    page = asked.get("/api/correlation?ticker=ABC&with= etf ").get_json()
    assert page["coefficient"] == pytest.approx(0.5) and page["months"] == len(page["returns"]) == 36
    assert (page["ticker"], page["other"], page["first"]) == ("abc", "etf", "2021-02-28")
    assert set(page["returns"][0]) == {"month", "ticker", "other"}

    for query, status, message in (("ticker=abc", 400, "second ticker"), ("with=etf", 400, "Give a ticker"),
                                   ("ticker=brk.b&with=BRK-B", 400, "two different tickers"),
                                   ("ticker=abc&with=zzz", 404, "no prices for ZZZ")):
        answer = asked.get(f"/api/correlation?{query}")
        assert answer.status_code == status and message in answer.get_json()["error"]
    assert client.get("/api/correlation?ticker=abc&with=etf").status_code == 404     # no prices on that server


def _month_ends(returns):
    ends = pd.date_range("2021-01-31", periods=len(returns) + 1, freq="ME").date
    return pd.Series([100.0, *(100 * pd.Series(returns).add(1).cumprod())], index=ends)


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
    row = next(i for i, row in enumerate(data["rows"]) if row["label"] == "Price/earnings (fiscal year)")
    assert data["summaries"][0]["figures"][row]["value"] == pytest.approx(30.0)      # 60 / 2.0
    assert client.get("/api/financial_summary?tickers=zzz").status_code == 404
    assert client.get("/api/financial_summary").status_code == 400


def test_company(client, fund_client):
    data = client.get("/api/company?ticker=ABC").get_json()
    assert data["company"]["name"] == "ABC CORP" and data["latest_period"] == "2010Q2"
    assert data["latest_year"] == "2009" and data["quote"] == {"price": 60.0, "date": "2026-11-30"} and data["ticker"] == "abc"
    assert fund_client.get("/api/company?ticker=etf").get_json()["fund_ticker"] == "etf"
    assert client.get("/api/company?ticker=zzz").status_code == 404


def test_search(client):
    assert client.get("/api/search?q=abc").status_code == 404                  # not wired in: says so
    client.application.config["DRAUPNIR_SEARCH"] = lambda text: [SearchHit("abc", f"found {text}", STOCK)]
    assert client.get("/api/search?q= abc ").get_json() == [{"ticker": "abc", "name": "found abc", "kind": "stock"}]


def test_industry_medians_are_their_own_request():
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"FCF yield": (0.05, 3)})
    client = ratios_app(comparison)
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


def test_unknown_ratio_standard(client):
    assert client.get("/api/ratios?ticker=abc&standard=lynch").status_code == 404


def _with_annual_eps(rows=FINANCIALS):
    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10.0))])
    return pd.concat([rows, annual]).reindex(columns=list(FINANCIAL_COLUMNS))


def _summary_client():
    names = {"ko": "COCA COLA CO", "pep": "PEPSICO INC", "kdp": "KEURIG DR PEPPER INC"}
    app = create_app(storage.CompanyStore(lambda t: ({**COMPANY, "ticker": t, "name": names[t]}, _with_annual_eps())),
                     price=lambda ticker, day: 50.0, quote=lambda t: (60.0, date(2026, 11, 30)),
                     listing=lambda t: None, tickers=lambda: [],
                     industry_companies=lambda t: ("Beverages", (("ko", 0.5), ("pep", 0.25), ("kdp", 0.1))))
    return app.test_client()


def test_financial_summary_sets_each_ticker_beside_its_related_company():
    data = _summary_client().get("/api/financial_summary?tickers=ko").get_json()
    assert [s["company_name"] for s in data["summaries"]] == ["COCA COLA CO", "PEPSICO INC"]
    assert data["related_to"] == {"pep": "closest in size to KO in Beverages"}


def test_financial_summary_compares_against_a_chosen_company():
    data = _summary_client().get("/api/financial_summary?tickers=ko&compare=kdp").get_json()
    assert [s["company_name"] for s in data["summaries"]] == ["COCA COLA CO", "KEURIG DR PEPPER INC"]   # replaces PEP
    assert data["related_to"] == {"kdp": "chosen for comparison"}


def test_consensus_on_statements_summary_and_ratios():
    from draupnir.models.valuation import EpsConsensus

    def consensus(ticker):
        if ticker != "abc":
            raise AnalysisError("Yahoo Finance has no analyst EPS estimates for ZZZ.")
        return EpsConsensus(last_year_eps=4.0, next_year_eps=4.84, analysts=12, this_year_eps=4.4)

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, _with_annual_eps())), price=lambda t, d: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], consensus=consensus)
    client = app.test_client()
    line = client.get("/api/statements?ticker=abc&basis=quarterly").get_json()["consensus"]
    figures = {key: figure["value"] for key, figure in line["figures"].items()}
    assert line["analysts"] == 12 and figures["eps_this_year"] == 4.4 and figures["eps_next_year"] == 4.84
    assert figures["expected_growth"] == pytest.approx(0.1)                        # (4.84 / 4)^(1/2) - 1
    assert figures["forward_pe"] == pytest.approx(60 / 4.84)
    assert client.get("/api/statements?ticker=zzz&basis=quarterly").get_json()["consensus"] == {
        "error": "Yahoo Finance has no analyst EPS estimates for ZZZ."}
    assert client.get("/api/ratios?ticker=abc").get_json()["consensus"]["analysts"] == 12
    summary = client.get("/api/financial_summary?tickers=abc").get_json()
    growth = next(i for i, row in enumerate(summary["rows"]) if row["label"] == "Expected EPS growth")
    assert summary["summaries"][0]["figures"][growth]["value"] == pytest.approx(0.1)


def test_beta_on_ratios_and_capm_discount_in_dcf():
    from draupnir.models.valuation import Beta, CapmInputs
    days = []

    def capm(ticker, day):
        days.append(day)
        return CapmInputs(Beta(1.3, 1.2, 60, date(2005, 7, 31), day, "SPY"), 0.04, day)

    app = create_app(storage.CompanyStore(lambda t: (COMPANY, FINANCIALS)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None, tickers=lambda: [], capm=capm)
    client = app.test_client()
    report = client.get("/api/ratios?ticker=abc").get_json()["report"]
    ratios = {r["name"]: r["value"] for group in report["groups"] for r in group["ratios"]}
    assert ratios["Adjusted beta"] == 1.2 and ratios["Cost of equity (CAPM)"] == pytest.approx(0.1)   # 0.04 + 1.2 x 0.05
    steps = client.get("/api/valuation/dcf?ticker=abc").get_json()["result"]["steps"]
    assert "Beta (adjusted)" in [s["label"] for s in steps]
    assert any(s["formula"].endswith("CAPM cost of equity") for s in steps)
    assert days == [date(2026, 11, 30), date(2010, 6, 30)]     # ratios: today; DCF: the period end


def test_valuation_warnings(client):
    warnings = client.get("/api/valuation/dcf?ticker=abc").get_json()["result"]["warnings"]
    assert any("Cost of equity assumed at 9%" in warning["text"] and warning["title"] for warning in warnings)


def test_graham_growth_formula():
    from tests.services.test_graham import AAA, _company

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _company())), price=lambda ticker, day: 50.0,
                     quote=lambda ticker: (30.0, date(2026, 12, 2)), listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}),
                     tickers=lambda: [], aaa_yield=AAA)
    growth = app.test_client().get("/api/graham?ticker=abc").get_json()["rating"]["growth_value"]
    assert growth["value"] == pytest.approx(77.48, abs=0.005) and growth["verdict"] == "Undervalued by 158.27%."


def test_graham_ratios_use_the_warrant_adjusted_price():
    # 2 warrants at $5 = $10 over 10 shares: $1 a share on top of the $60 quote.
    warrants = pd.DataFrame([{"stmt": "BS", "tag_renamed": "Warrants Outstanding", "value": 2.0, "fy": "2010",
                              "fq": "Q2", "qtrs": "0", "data_date": "20100630"}])
    rows = pd.concat([FINANCIALS, warrants]).reindex(columns=list(FINANCIAL_COLUMNS))
    app = create_app(storage.CompanyStore(lambda t: (COMPANY, rows)), price=lambda ticker, day: 50.0,
                     quote=lambda t: (60.0, date(2026, 11, 30)), listing=lambda t: None, tickers=lambda: [],
                     warrant_price=lambda t: ("ABCW", 5.0, date(2026, 11, 30)))
    client = app.test_client()
    graham_view = client.get("/api/ratios?ticker=abc&standard=graham").get_json()["report"]["warrants"]
    assert graham_view["adjusted_price"] == pytest.approx(61.0) and "ABCW" in graham_view["source"]
    assert client.get("/api/ratios?ticker=abc").get_json()["report"]["warrants"] is None


def test_portfolio_leaves_out_options_and_unpriced_holdings():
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
    export = EXPORT.replace(
        "X2,IRA,Pending", "X2,IRA, -AAA270115C300,AAA JAN 15 2027 $300 CALL,1,$5.00,,$500.00,,,,,,$400.00,,Cash,\nX2,IRA,Pending")
    page = app.test_client().post("/api/portfolio", data={"positions": (io.BytesIO(export.encode()), "p.csv")},
                                  content_type="multipart/form-data")
    report = page.get_json()["report"]
    assert page.status_code == 200 and report["portfolio"]["as_of"] == "2026-12-06"
    assert [p["symbol"] for p in report["portfolio"]["skipped"]] == ["-AAA270115C300"]
    assert "BRK.B" in [h["position"]["symbol"] for h in report["holdings"]]
    assert [symbol for symbol, _ in report["backtest"]["excluded"]] == ["BRK.B"]
    assert any("AAA is" in w["text"] for w in report["warnings"])


def test_graham_target_when_the_warrants_alone_are_worth_more():
    from tests.services.test_graham import AAA, _company, _listed, _with_warrants

    app = create_app(storage.CompanyStore(lambda ticker: (COMPANY, _with_warrants(_company()))),
                     price=lambda ticker, day: 50.0, quote=lambda ticker: (24.5, date(2026, 12, 2)),
                     listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}), tickers=lambda: [], aaa_yield=AAA,
                     warrant_price=_listed(50.0))                                 # $47.00 of warrants per share
    rating = app.test_client().get("/api/graham?ticker=abc").get_json()["rating"]
    assert rating["margin_of_safety"]["target_price"] == pytest.approx(39.0)
    assert rating["target_quoted_price"] is None                                   # no quoted price leaves the margin


def test_bond_fund_figures(fund_client):
    data = fund_client.get("/api/fund?ticker=bond").get_json()
    bond = data["bond"]
    assert bond["duration"] == pytest.approx(5.0) and bond["priced_weight"] == pytest.approx(0.98)
    assert "3-5 years" in [name for name, _ in bond["maturities"]]
    assert "US Treasury" in [name for name, _ in bond["issuers"]]
    assert data["profile"]["credit_quality"] == [["AAA", 0.6], ["BBB", 0.4]]


def test_unsupported_fund_keeps_price_costs_and_beta(fund_client):
    data = fund_client.get("/api/fund?ticker=gld").get_json()
    assert data["kind"] == "other" and data["quote"]["price"] == 101.0
    assert data["profile"]["expense_ratio"] == 0.004 and data["capm"]["beta"]["raw"] == 0.12


def test_buffettology_gives_the_return_at_todays_price_for_each_exit_pe():
    from tests.services.test_valuation_buffett import _company, _price

    def fetch(ticker):
        return COMPANY, _company()

    client = create_app(storage.CompanyStore(fetch), price=lambda ticker, day: _price(day),
                        quote=lambda ticker: (31.0, date(2026, 12, 21)), listing=lambda ticker: ListingHistory(None, {}),
                        tickers=lambda: [{"ticker": "abc", "name": "ABC CORP"}]).test_client()
    model = client.get("/api/valuation/buffett").get_json()["model"]
    assert model["params"] == {"years": 15, "discount": 0.12, "exit_pe": None, "max_pe": None, "growth": None,
                               "growth_years": 5, "final_growth": 0.04, "payout": None}
    assert model["blank"] == {"exit_pe": "past P/E range", "max_pe": "industry's", "growth": "ROE x share kept",
                              "payout": "last fiscal year's"}
    data = client.get("/api/valuation/buffett?ticker=abc&period=2025Q4&years=2&discount=0.1").get_json()
    assert [s["value"] for s in data["result"]["scenarios"]] == [22.0, 31.0, 40.0]
    assert data["result"]["dividends"] == [1.1, 1.21]
    assert data["quote"]["returns"][1] == 0.1               # $31 today is the median P/E's 10% value
    assert "has to grow 10.00% a year" in data["quote"]["assumes"]
    assert data["quote"]["growth"] == {"needed": 0.1, "own": 0.1, "past": 0.0}
    assert data["result"]["projection"]["start_from"].startswith("$2.20 in year 1")
    assert data["quote"]["returns"][0] < 0.1 < data["quote"]["returns"][2]
    bad = client.get("/api/valuation/buffett?ticker=abc&period=2025Q4&exit_pe=-3")
    assert bad.status_code == 422 and "exit_pe must be positive" in bad.get_json()["error"]


def test_graham_finder_starts_a_search_and_gives_its_results(client):
    match = GrahamMatch("abc", "ABC CORP", "Industrials", "Defensive", 2025, 15.0, date(2026, 12, 31), "Graham Number", 20.0, True)

    class Finder:
        started = False

        def start(self):
            self.started = True

        def status(self):
            report = FinderReport(datetime(2026, 12, 31, tzinfo=UTC), 6000, 800, 50, 5, (match,))
            return FinderStatus(self.started, 0, None, 0, "", report)

    assert client.get("/api/graham/finder").status_code == 404          # none on this server
    client.application.config["DRAUPNIR_GRAHAM_FINDER"] = Finder()
    page = client.get("/api/graham/finder").get_json()
    assert page["running"] is False and page["report"]["finished"] == "2026-12-31T00:00:00+00:00"
    assert page["report"]["matches"][0]["discount"] == 0.25
    assert client.post("/api/graham/finder", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/graham/finder").get_json()["running"] is False
    started = client.post("/api/graham/finder", headers={"Sec-Fetch-Site": "same-origin"})
    assert started.status_code == 202 and started.get_json()["running"] is True
