import json
from datetime import date

import pandas as pd
import pytest

from draupnir.clients import yahoo
from draupnir.models.errors import AnalysisError

ESTIMATES = pd.DataFrame(
    {"avg": [6.0, 7.0], "yearAgoEps": [5.0, 6.0], "numberOfAnalysts": [30, 28]},
    index=["0y", "+1y"],
)


class _Ticker:
    def __init__(self, estimates=ESTIMATES, growth=None, growth_error=None):
        self._estimates, self._growth, self._growth_error = estimates, growth, growth_error

    @property
    def earnings_estimate(self):
        if isinstance(self._estimates, Exception):
            raise self._estimates
        return self._estimates

    @property
    def growth_estimates(self):
        if self._growth_error:
            raise self._growth_error
        return self._growth


def _consensus(monkeypatch, ticker):
    monkeypatch.setattr(yahoo.yf, "Ticker", lambda symbol: ticker)
    yahoo._eps_consensus.cache_clear()
    return yahoo.eps_consensus("TEST")


def test_growth_estimates_failure_keeps_eps_estimates(monkeypatch):
    consensus = _consensus(monkeypatch, _Ticker(growth_error=ConnectionError("timeout")))
    assert (consensus.last_year_eps, consensus.next_year_eps, consensus.analysts) == (5.0, 7.0, 28)
    assert consensus.long_term_growth is None


def test_long_term_growth_read_when_available(monkeypatch):
    growth = pd.DataFrame({"stockTrend": [0.12]}, index=["LTG"])
    assert _consensus(monkeypatch, _Ticker(growth=growth)).long_term_growth == 0.12


def test_earnings_estimate_failure_is_an_analysis_error(monkeypatch):
    with pytest.raises(AnalysisError, match="unavailable"):
        _consensus(monkeypatch, _Ticker(estimates=ConnectionError("timeout")))


def test_fund_multiples_are_inverted_from_yahoos_table():

    table = pd.DataFrame({"SPY": [0.045, 0.2, None, -0.01], "Category Average": [None] * 4},
                         index=["Price/Earnings", "Price/Book", "Price/Sales", "Price/Cashflow"])
    assert yahoo._multiple(table, "Price/Earnings") == pytest.approx(22.22, abs=0.01)
    assert yahoo._multiple(table, "Price/Book") == pytest.approx(5.0)
    assert yahoo._multiple(table, "Price/Sales") is None and yahoo._multiple(table, "Price/Cashflow") is None
    assert yahoo._multiple(None, "Price/Earnings") is None


class _Answer:
    def __init__(self, body):
        self.text = body

    def json(self):
        return json.loads(self.text)


def test_search_does_not_remember_a_faulty_answer(monkeypatch):
    good = {"quotes": [{"symbol": "AAPL", "quoteType": "EQUITY", "longname": "Apple Inc."}, {"symbol": "ODD"}]}
    bodies = iter(["<html>busy</html>", '{"finance": {"error": "busy"}}', json.dumps(good)])
    monkeypatch.setattr(yahoo.YfData, "get", lambda self, url, params=None, timeout=30: _Answer(next(bodies)))
    yahoo._search.cache_clear()
    yahoo.YfData.cache_get.cache_clear()
    for _ in range(2):
        with pytest.raises(AnalysisError, match="search"):
            yahoo.search("apple")
    assert [(hit.ticker.lower(), hit.name) for hit in yahoo.search("apple")] == [("aapl", "Apple Inc.")]
    assert len(yahoo.search("apple")) == 1      # kept: no fourth answer to give
    yahoo._search.cache_clear()
    yahoo.YfData.cache_get.cache_clear()


def test_share_sum_adds_the_asset_classes_yahoo_gives():
    from draupnir.clients.yahoo import _share_sum

    assert _share_sum({"preferredPosition": 0.01, "otherPosition": 0.0002}, "preferredPosition", "otherPosition") == 0.0102
    assert _share_sum({}, "preferredPosition") is None


def test_classification_uses_the_fund_sector_names(monkeypatch):
    infos = {"O": {"sectorKey": "real-estate", "industry": "REIT - Retail"}, "KO": {"sectorKey": "consumer-defensive",
             "industry": "Beverages"}, "ODD": {}}
    monkeypatch.setattr(yahoo.yf, "Ticker", lambda symbol: type("T", (), {"info": infos[symbol]})())
    yahoo.classification.cache_clear()
    assert yahoo.classification("O").sector == "Real Estate" and yahoo.classification("KO").sector == "Consumer Staples"
    with pytest.raises(AnalysisError, match="no sector for ODD"):
        yahoo.classification("ODD")
    yahoo.classification.cache_clear()


def test_a_failed_price_history_is_an_analysis_error(monkeypatch):
    def refuse(self, **asked):
        raise ConnectionError("timeout")

    monkeypatch.setattr(yahoo.yf, "Ticker", lambda symbol: type("T", (), {"history": refuse})())
    with pytest.raises(AnalysisError, match="prices for FAILS are unavailable: timeout"):
        yahoo.adjusted_closes("fails", date(2021, 1, 1), date(2026, 1, 1))
