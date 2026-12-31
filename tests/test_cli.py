from datetime import date

import pytest
import requests

from draupnir import cli
from draupnir.cli import _classify, build_parser, load_fund
from draupnir.clients.sec import FundId
from draupnir.models.errors import AnalysisError
from draupnir.models.fund import NportFiling
from draupnir.models.graham import ListingHistory


def test_command_required():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_serve_defaults():
    args = build_parser().parse_args(["serve"])
    assert args.port == 5001 and not args.debug


def test_all_defaults():
    args = build_parser().parse_args(["all"])
    assert args.port == 5001 and args.handler.__name__ == "_all"



class _FakeSec:
    """SEC client double: N-PORT filings as SecClient.nport_filings orders them."""

    def __init__(self, filings, reports=None):
        self.filings, self.reports, self.read = filings, reports or {}, []

    def fund_for(self, ticker):
        return FundId(1, "S1")

    def nport_filings(self, fund):
        return self.filings

    def filing_file(self, cik, accession, name):
        from tests.services.test_nport import FILING

        self.read.append(accession)
        report = self.reports.get(accession, "2026-09-30")
        return None if report is None else FILING.format(series="Example", report=report)


def test_fund_holdings_come_from_the_first_filing_only():
    sec = _FakeSec([NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
                    NportFiling(1, "june", date(2026, 12, 1), "NPORT-P", date(2026, 6, 30))])
    holdings = load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids))
    assert holdings.accession == "sept" and holdings.report_date == date(2026, 9, 30) and sec.read == ["sept"]


def test_fund_loads_without_tickers_when_the_lookup_fails():
    def unreachable(ids):
        raise requests.ConnectionError("timed out")

    sec = _FakeSec([NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30))])
    holdings = load_fund("etf", sec, ticker_lookup=unreachable)        # the future has no ticker: a lookup is tried
    assert [h.ticker for h in holdings.holdings] == ["AAPL", None, None]


def test_a_filing_with_no_listed_period_is_read_when_it_could_be_later():
    sec = _FakeSec([NportFiling(1, "june", date(2026, 8, 28), "NPORT-P", date(2026, 6, 30)),
                    NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", None),
                    NportFiling(1, "march", date(2026, 5, 29), "NPORT-P", None)],
                   reports={"june": "2026-06-30", "march": "2026-03-31"})
    holdings = load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids))
    assert holdings.accession == "sept" and holdings.report_date == date(2026, 9, 30)
    assert sec.read == ["june", "sept"]                 # march was filed before June ended: not read


def test_an_amendment_with_no_listed_period_wins_its_period():
    sec = _FakeSec([NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
                    NportFiling(1, "sept-a", date(2026, 12, 2), "NPORT-P/A", None)])
    assert load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids)).accession == "sept-a"


def test_only_unlisted_filings_newest_period_wins():
    sec = _FakeSec([NportFiling(1, "june", date(2026, 12, 1), "NPORT-P", None),
                    NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", None)],
                   reports={"june": "2026-06-30"})
    assert load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids)).accession == "sept"


def test_a_late_filing_of_an_older_period_is_read_and_loses():
    sec = _FakeSec([NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
                    NportFiling(1, "june-a", date(2026, 12, 3), "NPORT-P/A", None)],
                   reports={"june-a": "2026-06-30"})
    holdings = load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids))
    assert holdings.accession == "sept" and sec.read == ["sept", "june-a"]


def test_an_unreadable_filing_is_skipped():
    sec = _FakeSec([NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
                    NportFiling(1, "broken", date(2026, 12, 3), "NPORT-P/A", None)],
                   reports={"broken": None})
    assert load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids)).accession == "sept"


def test_no_readable_filing_is_an_error():
    sec = _FakeSec([NportFiling(1, "broken", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30))],
                   reports={"broken": None})
    with pytest.raises(AnalysisError, match="no primary document"):
        load_fund("etf", sec)


def test_an_unreadable_listed_filing_falls_back_to_the_next_listed():
    sec = _FakeSec([NportFiling(1, "sept-a", date(2026, 12, 3), "NPORT-P/A", date(2026, 9, 30)),
                    NportFiling(1, "sept", date(2026, 11, 25), "NPORT-P", date(2026, 9, 30)),
                    NportFiling(1, "old", date(2019, 8, 29), "NPORT-P", None)],
                   reports={"sept-a": None, "old": "2019-06-30"})
    holdings = load_fund("etf", sec, ticker_lookup=lambda ids: [None] * len(ids))
    assert holdings.accession == "sept" and sec.read == ["sept-a", "sept"]


class _TrustSec:
    """SEC client double for a registrant that is not on the fund list: a commodity trust unless `sic` says otherwise."""

    def __init__(self, sic="6221"):
        self.sic = sic

    def listed_fund(self, ticker):
        return None

    def fund_for(self, ticker):
        return None

    def cik_for(self, ticker):
        return 7

    def submissions(self, cik):
        return {"sic": self.sic, "filings": {"recent": {"form": ["10-K", "10-Q"]}}}


def test_commodity_trust_is_a_fund_with_no_holdings_report(monkeypatch):
    from draupnir.cli import load_company
    from draupnir.clients import yahoo
    from draupnir.models.errors import FundTickerError

    monkeypatch.setattr(yahoo, "quote_type", lambda ticker: "ETF")
    assert load_fund("gld", _TrustSec()) is None
    with pytest.raises(FundTickerError):
        load_company("gld", _TrustSec())
    def unreachable(ticker):
        raise AnalysisError("Yahoo Finance is rate limiting")

    monkeypatch.setattr(yahoo, "quote_type", unreachable)              # not cached as a company: raised
    with pytest.raises(AnalysisError, match="cannot say whether it is an ETF"):
        load_company("gld", _TrustSec())
    monkeypatch.setattr(yahoo, "quote_type", lambda ticker: "EQUITY")     # a broker under the same code
    with pytest.raises(AnalysisError, match="not a fund SEC lists"):
        load_fund("abc", _TrustSec())
    with pytest.raises(AnalysisError, match="not a fund SEC lists"):
        load_fund("abc", _TrustSec(sic="3571"))


def test_classify_turns_sec_failures_into_analysis_errors():
    class Sec:
        def __init__(self, failure):
            self.failure = failure

        def cik_for(self, ticker):
            if self.failure:
                raise self.failure
            return None if ticker == "zzz" else 320193

        def submissions(self, cik):
            return {"cik": str(cik), "sic": "3571", "sicDescription": "ELECTRONIC COMPUTERS"}

    assert _classify(Sec(None))("aapl").sector == "Information Technology"
    with pytest.raises(AnalysisError, match="not in SEC's ticker list"):
        _classify(Sec(None))("zzz")
    for failure in (requests.ConnectionError("down"), ValueError("not JSON")):
        with pytest.raises(AnalysisError, match="SEC did not answer"):
            _classify(Sec(failure))("aapl")


def test_the_graham_finder_rates_with_yahoos_dividends_and_lets_pages_go_first(monkeypatch):
    from draupnir.clients import yahoo
    from tests.services.test_graham import _company

    class Sec:
        exchange_listed = frame = None

        def __init__(self, behind=None):
            self.behind = behind

        def in_background(self):
            return self.behind
    clients = []

    def load(ticker, sec):
        clients.append(sec)
        return {"name": "ABC CORP", "sic": 3571, "sector": "Industrials"}, _company(range(2001, 2011))
    monkeypatch.setattr(cli, "load_company", load)
    monkeypatch.setattr(yahoo, "latest_price", lambda ticker: (20.0, date(2026, 12, 31)))
    monkeypatch.setattr(yahoo, "listing_history", lambda ticker: ListingHistory(date(1980, 1, 2), dict.fromkeys(range(1981, 2012), 1.0)))
    behind = Sec()
    rating, sector = cli._graham_finder(Sec(behind))._rate("abc")
    assert clients == [behind] and sector == "Industrials"
    assert rating.grade == "Defensive"      # twenty years of dividends, of which SEC's figures have ten


def test_a_company_without_a_trading_record_counts_as_failed(monkeypatch):
    from draupnir.clients import yahoo

    def none(ticker):
        raise AnalysisError("Yahoo Finance has no trading history for ABC.")
    monkeypatch.setattr(cli, "load_company", lambda ticker, sec: ({"name": "ABC", "sic": 1}, None))
    monkeypatch.setattr(yahoo, "listing_history", none)
    with pytest.raises(AnalysisError, match="no trading history"):
        cli.graham_rating("abc", None)
