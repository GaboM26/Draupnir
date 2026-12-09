from draupnir.clients import openfigi


class _Response:
    def __init__(self, jobs):
        self.jobs = jobs

    def raise_for_status(self):
        pass

    def json(self):
        return [{"data": [{"ticker": {"037833100": "AAPL", "084670702": "BRK/B"}[job["idValue"]]}]}
                if job["idValue"] in ("037833100", "084670702") else {"warning": "No identifier found."}
                for job in self.jobs]


def test_tickers_in_order_in_batches(monkeypatch):
    calls = []

    def post(url, json, headers, timeout):
        calls.append((json, headers))
        return _Response(json)

    monkeypatch.setattr(openfigi.requests, "post", post)
    ids = [("cusip", "037833100"), ("isin", "XX0000000000")] * 6 + [("cusip", "084670702")]
    assert openfigi.tickers(ids) == ["AAPL", None] * 6 + ["BRK.B"]
    assert [len(jobs) for jobs, _ in calls] == [10, 3] and calls[0][1] == {}          # 10 a request without a key
    assert calls[0][0][1] == {"idType": "ID_ISIN", "idValue": "XX0000000000", "exchCode": "US"}
    calls.clear()
    openfigi.tickers(ids, api_key="k")
    assert [len(jobs) for jobs, _ in calls] == [13] and calls[0][1] == {"X-OPENFIGI-APIKEY": "k"}
