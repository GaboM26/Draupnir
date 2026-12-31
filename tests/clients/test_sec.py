import threading
import time
from datetime import date

import requests

from draupnir.clients import sec
from draupnir.models.fund import FundId, NportFiling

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
                                      "filingDate": ["2026-11-25", "2026-11-01", "2026-08-25"],
                                      "reportDate": ["2026-09-30", "", "2026-06-30"]}}}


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


def test_series_filings_by_report_period_in_their_own_folders(monkeypatch):
    registrant = {"filings": {"recent": {"form": ["NPORT-P", "NPORT-P"],
                                         "accessionNumber": ["0001410368-26-000385", "0000794105-26-000100"],
                                         "filingDate": ["2026-11-27", "2026-08-27"],
                                         "reportDate": ["2026-09-30", "2026-06-30"]}}}
    client = _client(monkeypatch, {sec.SUBMISSIONS_URL.format(cik=794105): registrant})
    assert client.nport_filings(FundId(794105, "S000002564")) == [
        NportFiling(794105, "0001410368-26-000385", date(2026, 11, 27), "NPORT-P", date(2026, 9, 30)),
        NportFiling(794105, "0000794105-26-000100", date(2026, 8, 27), "NPORT-P", date(2026, 6, 30))]


def test_unit_trust_filings_come_from_its_submissions(monkeypatch):
    client = _client(monkeypatch, {sec.SUBMISSIONS_URL.format(cik=884394): SUBMISSIONS})
    assert client.nport_filings(FundId(884394)) == [
        NportFiling(884394, "a-2", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
        NportFiling(884394, "a-1", date(2026, 8, 25), "NPORT-P", date(2026, 6, 30))]


def test_latest_report_period_comes_first_whenever_it_was_filed(monkeypatch):
    # filed newest first: a March amendment, an overdue June report, then September's and its amendment
    index = {"filings": {"recent": {"form": ["NPORT-P/A", "NPORT-P", "NPORT-P/A", "NPORT-P", "NPORT-P"],
                                    "accessionNumber": ["amends-march", "late-june", "amends-sept", "sept", "unlisted"],
                                    "filingDate": ["2026-12-05", "2026-12-01", "2026-11-28", "2026-11-25", "2026-12-06"],
                                    "reportDate": ["2026-03-31", "2026-06-30", "2026-09-30", "2026-09-30", ""]}}}
    client = _client(monkeypatch, {sec.SUBMISSIONS_URL.format(cik=1): index})
    assert [f.accession for f in client.nport_filings(FundId(1))] == [
        "amends-sept", "sept", "late-june", "amends-march", "unlisted"]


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


def test_exchange_listed_gives_one_ticker_per_company_and_none_over_the_counter(monkeypatch):
    client = _client(monkeypatch, {sec.EXCHANGE_TICKERS_URL: {"fields": ["cik", "name", "ticker", "exchange"], "data": [
        [1, "Alphabet", "GOOGL", "Nasdaq"], [1, "Alphabet", "GOOG", "Nasdaq"], [2, "Foreign", "FRGNY", "OTC"],
        [3, "Unlisted", "UNL", None]]}})
    assert client.exchange_listed() == {1: "googl"}


def test_a_frame_gives_each_companys_figure_and_is_empty_when_sec_has_none(monkeypatch):
    client = sec.SecClient("Test test@example.com")
    urls = []

    def get(url):
        urls.append(url)
        response = requests.Response()
        response.status_code = 404 if "CY2027" in url else 200
        response._content = b'{"data": [{"cik": 320193, "val": 5}]}'
        return response
    monkeypatch.setattr(client, "_get", get)
    assert client.frame("NetIncomeLoss", "CY2025") == {320193: 5.0}
    assert urls == ["https://data.sec.gov/api/xbrl/frames/us-gaap/NetIncomeLoss/USD/CY2025.json"]
    assert client.frame("NetIncomeLoss", "CY2027") == {}
    client.frame("EarningsPerShareDiluted", "CY2025", unit="USD-per-shares")
    assert urls[-1].endswith("/EarningsPerShareDiluted/USD-per-shares/CY2025.json")


def test_background_requests_let_the_others_go_first(monkeypatch):
    monkeypatch.setattr(sec, "MIN_INTERVAL_S", 0.02)
    client = sec.SecClient("Test test@example.com")
    behind = client.in_background()
    order, lock = [], threading.Lock()

    class Session:
        def get(self, url, timeout):
            with lock:
                order.append((url, time.monotonic()))
            return _Response()
    client._session = behind._session = Session()
    background = [threading.Thread(target=behind._get, args=("behind",)) for _ in range(30)]
    for thread in background:
        thread.start()
    for _ in range(5):
        client._get("page")
    assert sum(url == "behind" for url, _ in order) < 15        # most still wait when the page is done
    for thread in background:
        thread.join(timeout=30)
    assert len(order) == 35
    times = [at for _, at in order]
    assert times[-1] - times[0] >= 34 * 0.02 * 0.9              # one pace for both


def test_a_page_waiting_holds_the_background_back():
    pace = sec._Pace()
    pace._waiting = 1
    done = threading.Event()

    def background():
        pace.wait_turn(background=True)
        done.set()
    threading.Thread(target=background, daemon=True).start()
    assert not done.wait(0.4)
    pace._waiting = 0
    assert done.wait(5)
