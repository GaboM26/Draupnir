from datetime import date

import requests

from draupnir.clients import sec
from draupnir.models.fund import FundId

FEED = b"""<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><content type="text/xml">
    <accession-number>0000794105-26-000100</accession-number><filing-date>2026-08-27</filing-date>
    <filing-href>https://www.sec.gov/Archives/edgar/data/794105/000079410526000100/x-index.htm</filing-href>
    <filing-type>NPORT-P</filing-type></content></entry>
  <entry><content type="text/xml">
    <accession-number>0001410368-26-000385</accession-number><filing-date>2026-11-27</filing-date>
    <filing-href>https://www.sec.gov/Archives/edgar/data/794105/000141036826000385/x-index.htm</filing-href>
    <filing-type>NPORT-P</filing-type></content></entry>
  <entry><content type="text/xml">
    <accession-number>0000794105-26-000999</accession-number><filing-date>2026-12-01</filing-date>
    <filing-href>https://www.sec.gov/Archives/edgar/data/794105/000079410526000999/x-index.htm</filing-href>
    <filing-type>NPORT-EX</filing-type></content></entry>
</feed>"""


class _Response:
    status_code = 200
    content = FEED

    def raise_for_status(self):
        pass


def _client(monkeypatch, json_by_url):
    client = sec.SecClient("Test test@example.com")
    monkeypatch.setattr(client, "_json", lambda url: json_by_url[url])
    monkeypatch.setattr(client, "_get", lambda url: _Response())
    return client


SUBMISSIONS = {"filings": {"recent": {"form": ["NPORT-P", "497", "NPORT-P"],
                                      "accessionNumber": ["a-2", "b", "a-1"],
                                      "filingDate": ["2026-11-25", "2026-11-01", "2026-08-25"]}}}


def test_fund_lookup_uses_fund_list_then_unit_trusts(monkeypatch):
    client = _client(monkeypatch, {
        sec.FUND_TICKERS_URL: {"fields": ["cik", "seriesId", "classId", "symbol"],
                               "data": [[36405, "S000002839", "C000092055", "VOO"]]},
        sec.TICKERS_URL: {"0": {"cik_str": 884394, "ticker": "SPY", "title": "SPDR S&P 500 ETF TRUST"},
                          "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}},
        sec.SUBMISSIONS_URL.format(cik=884394): SUBMISSIONS,
        sec.SUBMISSIONS_URL.format(cik=320193): {"filings": {"recent": {"form": ["10-K", "NPORT-P"]}}},
    })
    assert client.fund_for("voo") == FundId(36405, "S000002839")
    assert client.fund_for("SPY") == FundId(884394)
    assert client.fund_for("aapl") is None and client.fund_for("nope") is None


def test_series_filings_newest_first_in_their_own_folders(monkeypatch):
    client = _client(monkeypatch, {})
    assert client.nport_filings(FundId(794105, "S000002564")) == [
        (794105, "0001410368-26-000385", date(2026, 11, 27), "NPORT-P"),
        (794105, "0000794105-26-000100", date(2026, 8, 27), "NPORT-P")]


def test_unit_trust_filings_come_from_its_submissions(monkeypatch):
    client = _client(monkeypatch, {sec.SUBMISSIONS_URL.format(cik=884394): SUBMISSIONS})
    assert client.nport_filings(FundId(884394)) == [(884394, "a-2", date(2026, 11, 25), "NPORT-P"),
                                                  (884394, "a-1", date(2026, 8, 25), "NPORT-P")]


def test_unavailable_fund_list_falls_back_to_unit_trusts_and_is_retried(monkeypatch):
    responses = {sec.TICKERS_URL: {"0": {"cik_str": 884394, "ticker": "SPY", "title": "SPDR S&P 500 ETF TRUST"}},
                 sec.SUBMISSIONS_URL.format(cik=884394): SUBMISSIONS}

    def fetch(url):
        if url == sec.FUND_TICKERS_URL and url not in responses:
            raise requests.ConnectionError("timed out")
        return responses[url]

    client = _client(monkeypatch, {})
    monkeypatch.setattr(client, "_json", fetch)
    assert client.fund_for("spy") == FundId(884394)                  # unit trust found through its N-PORT filings
    assert client.listed_fund("voo") is None
    responses[sec.FUND_TICKERS_URL] = {"fields": ["cik", "seriesId", "classId", "symbol"],
                                       "data": [[36405, "S000002839", "C000092055", "VOO"]]}
    assert client.listed_fund("voo") == FundId(36405, "S000002839")  # the failure was not cached
