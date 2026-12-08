from datetime import date

import pytest
import requests

from draupnir.cli import build_parser, load_company, load_fund
from draupnir.clients.sec import FundId
from draupnir.models.errors import AnalysisError


def test_command_required():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_serve_defaults():
    args = build_parser().parse_args(["serve"])
    assert args.port == 5000 and not args.debug


def test_all_defaults():
    args = build_parser().parse_args(["all"])
    assert args.port == 5000 and args.handler.__name__ == "_all"


class _FakeSec:
    """SEC client double: an N-PORT list (newest filed first) with each filing's report date."""

    def __init__(self, filings, report_dates, fund_list_error=None):
        self.filings, self.report_dates, self.fund_list_error, self.read = filings, report_dates, fund_list_error, []

    def fund_for(self, ticker):
        return FundId(1, "S1")

    def nport_filings(self, fund):
        return self.filings

    def filing_file(self, cik, accession, name):
        from tests.services.test_nport import FILING

        self.read.append(accession)
        return FILING.format(series="Example", report=self.report_dates[accession])

    def listed_fund(self, ticker):
        raise self.fund_list_error

    def cik_for(self, ticker):
        return None


def test_fund_amendment_of_an_older_period_does_not_replace_the_latest_report():
    sec = _FakeSec([(1, "amends-march", date(2026, 12, 1), "NPORT-P/A"), (1, "september", date(2026, 11, 25), "NPORT-P"),
                    (1, "june", date(2026, 8, 25), "NPORT-P")],
                   {"amends-march": "2026-03-31", "september": "2026-09-30", "june": "2026-06-30"})
    holdings = load_fund("etf", sec)
    assert holdings.report_date == date(2026, 9, 30) and holdings.accession == "september"
    assert sec.read == ["amends-march", "september"]        # stops at the newest original report


def test_fund_amendment_of_the_latest_period_wins():
    sec = _FakeSec([(1, "amends-september", date(2026, 12, 1), "NPORT-P/A"), (1, "september", date(2026, 11, 25), "NPORT-P")],
                   {"amends-september": "2026-09-30", "september": "2026-09-30"})
    assert load_fund("etf", sec).accession == "amends-september"


def test_stock_lookup_survives_an_unavailable_fund_list():
    sec = _FakeSec([], {}, fund_list_error=requests.ConnectionError("timed out"))
    with pytest.raises(AnalysisError, match="not in SEC's ticker list"):     # carried on to the company lookup
        load_company("abc", sec)
