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
    assert first.latest_period == "2009Q4"           # FY counts as Q4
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


def test_period_statements():
    rows = [("BS", "FY", "0"), ("IS", "FY", "4"), ("IS", "FY", "0"), ("IS", "Q4", "0"), ("IS", "Q4", "4"), ("IS", "Q3", "0")]
    financials = pd.DataFrame([{"fy": "2009", "stmt": s, "fq": fq, "qtrs": q} for s, fq, q in rows])
    q4 = storage.period_statements(financials, "2009", "Q4")
    assert sorted(zip(q4["stmt"], q4["fq"], q4["qtrs"])) == [
        ("BS", "FY", "0"), ("IS", "FY", "0"), ("IS", "FY", "4"), ("IS", "Q4", "0")]
    q3 = storage.period_statements(financials, "2009", "Q3")
    assert sorted(zip(q3["fq"], q3["qtrs"])) == [("FY", "0"), ("FY", "0"), ("Q3", "0")]
    assert storage.period_statements(financials, "2010", "Q1").empty
