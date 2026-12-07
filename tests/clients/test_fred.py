import pytest
import requests

from draupnir.clients import fred
from draupnir.models.errors import AnalysisError

KEY = "secret-key-123"


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code, self._payload = status_code, payload

    def json(self):
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


def _get(monkeypatch, result):
    def get(url, params, timeout):
        assert params["series_id"] == "DAAA" and params["api_key"] == KEY
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(fred.requests, "get", get)
    fred._aaa_yield.cache_clear()


def test_latest_reported_yield_skips_holidays(monkeypatch):
    _get(monkeypatch, _Response(payload={"observations": [{"date": "2026-12-05", "value": "."},
                                                          {"date": "2026-12-04", "value": "5.31"}]}))
    assert fred.aaa_yield(KEY) == (0.0531, fred.date(2026, 12, 4))


@pytest.mark.parametrize("result", [_Response(status_code=400),
                                    requests.ConnectionError(f"https://api.stlouisfed.org/?api_key={KEY}"),
                                    _Response(payload={"observations": [{"date": "2026-12-05", "value": "."}]})])
def test_failures_never_reveal_the_key(monkeypatch, result):
    _get(monkeypatch, result)
    with pytest.raises(AnalysisError) as error:
        fred.aaa_yield(KEY)
    assert KEY not in str(error.value) and error.value.__cause__ is None


@pytest.mark.parametrize("payload", [{"observations": [{"date": "2026-12-04", "value": "n/a"}]},
                                     {"observations": [{"value": "5.31"}]},
                                     {"observations": [{"date": "Dec 4", "value": "5.31"}]},
                                     {"observations": [None, "5.31"]},
                                     *({"observations": [{"date": "2026-12-04", "value": v}]}
                                       for v in ("0", "-1.2", "NaN", "Infinity", "-inf")),
                                     {"observations": {"value": "5.31"}},
                                     ["not", "an", "object"]])
def test_malformed_answers_are_analysis_errors(monkeypatch, payload):
    _get(monkeypatch, _Response(payload=payload))
    with pytest.raises(AnalysisError, match="no Aaa bond yield|no recent"):
        fred.aaa_yield(KEY)
