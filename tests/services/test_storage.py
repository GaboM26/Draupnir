from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services import storage


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self):
        return self.now


def _fetcher(calls, fail=False):
    def fetch(ticker):
        calls.append(ticker)
        if fail:
            raise ConnectionError("SEC unreachable")
        if ticker == "zzz":
            raise AnalysisError("ZZZ is not in SEC's ticker list.")
        return {"cik_id": 1, "ticker": ticker, "fy": 2009, "fp": "FY"}, pd.DataFrame({"value": [len(calls)]})
    return fetch


def test_fetches_once_then_serves_from_memory_until_stale():
    calls, clock = [], Clock()
    store = storage.CompanyStore(_fetcher(calls), max_age=timedelta(hours=12), now=clock)
    first = store.get("abc")
    assert first.latest_period == "2009Q4" and first.latest_year == "2009"     # FY counts as Q4
    assert store.get("abc") is first and calls == ["abc"]
    clock.now += timedelta(hours=13)
    assert store.get("abc").financials["value"].tolist() == [2] and calls == ["abc", "abc"]


def test_failed_refresh_keeps_old_copy_but_failed_first_fetch_raises():
    calls, clock = [], Clock()
    store = storage.CompanyStore(_fetcher(calls), now=clock)
    old = store.get("abc")
    store._fetch = _fetcher(calls, fail=True)
    clock.now += timedelta(days=1)
    assert store.get("abc") is old
    with pytest.raises(ConnectionError):
        store.get("new")
    store._fetch = _fetcher(calls)
    with pytest.raises(AnalysisError, match="ZZZ"):
        store.get("zzz")


def test_keeps_at_most_max_companies():
    calls = []
    store = storage.CompanyStore(_fetcher(calls), max_companies=2)
    for ticker in ("a", "b", "a", "c", "a"):
        store.get(ticker)
    assert calls == ["a", "b", "c"]                   # "b" was least recently used when "c" came in
    store.get("b")
    assert calls == ["a", "b", "c", "b"]


def test_statement_periods_go_back_from_the_start_newest_first():
    assert storage.statement_periods("2025", annual=True) == [(y, "FY") for y in ("2025", "2024", "2023", "2022", "2021")]
    assert storage.statement_periods("2025Q2", annual=False) == [
        ("2025", "Q2"), ("2025", "Q1"), ("2024", "Q4"), ("2024", "Q3"), ("2024", "Q2")]
    with pytest.raises(AnalysisError, match="2025"):
        storage.statement_periods("2025Q2", annual=True)
    with pytest.raises(AnalysisError):
        storage.statement_periods("2025", annual=False)


def test_periods_statements_keep_full_years_or_single_quarters():
    rows = [("2009", "FY", "4"), ("2009", "Q4", "0"), ("2009", "Q4", "4"), ("2009", "Q3", "0"), ("2009", "Q3", "3"),
            ("2008", "FY", "4"), ("2003", "FY", "4")]
    financials = pd.DataFrame([{"fy": fy, "fq": fq, "qtrs": q} for fy, fq, q in rows])
    years = storage.periods_statements(financials, storage.statement_periods("2009", annual=True))
    assert list(zip(years["fy"], years["fq"])) == [("2009", "FY"), ("2008", "FY")]
    quarters = storage.periods_statements(financials, storage.statement_periods("2009Q4", annual=False))
    assert list(zip(quarters["fq"], quarters["qtrs"])) == [("Q4", "0"), ("Q3", "0")]
