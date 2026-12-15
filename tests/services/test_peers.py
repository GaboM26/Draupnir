import threading
from datetime import UTC, date, datetime, timedelta

from draupnir.models.errors import AnalysisError
from draupnir.models.ratios import LOADING, MULTIPLE, READY, UNAVAILABLE, USD, USD_MILLIONS, IndustryComparison, Ratio, RatioGroup, RatioReport
from draupnir.services import peers, ratios

PE = {"abc": 10.0, "def": 20.0, "ghi": 30.0, "jkl": 40.0}


def _report(ticker: str, pe: float | None) -> RatioReport:
    return RatioReport(ticker, "2026Q3", date(2026, 9, 30), 50.0, date(2026, 11, 30),
                       (RatioGroup("Valuation", (Ratio("P/E", pe, MULTIPLE, "price / EPS"),
                                                 Ratio("PEG", None, MULTIPLE, "P/E / growth", "EPS not reported"),
                                                 Ratio("Book value (NAV) / share", 70.0, USD, "equity / shares"),
                                                 Ratio("Loan loss provision", 5e9, USD_MILLIONS, "provision"))),))


def _medians(report=lambda t: _report(t, PE[t]), tickers=("ABC", "DEF", "GHI", "JKL", "ZZZ")):
    def industry(ticker):
        if ticker == "nope":
            raise AnalysisError("Yahoo Finance lists no industry for NOPE.")
        return "Widgets", tickers

    def peer(ticker):
        if ticker == "zzz":
            raise AnalysisError("ZZZ is not in SEC's ticker list.")
        return report(ticker)

    return peers.IndustryMedians(industry, peer)


def test_median_leaves_out_the_company_and_peers_without_figures():
    comparison = _medians().wait("abc", timeout=10)
    assert comparison.state == READY and comparison.industry == "Widgets"
    assert comparison.peers == ("DEF", "GHI", "JKL")                  # ABC itself and ZZZ (no SEC figures) left out
    assert comparison.medians == {"P/E": (30.0, 3)}                  # PEG: no values; dollar amounts: no median
    assert _medians().wait("zzz", timeout=10).medians["P/E"] == (25.0, 4)


def test_a_ratio_needs_three_peers_for_a_median():
    comparison = _medians(tickers=("ABC", "DEF", "GHI")).wait("abc", timeout=10)
    assert comparison.medians == {} and "Too few" in comparison.message


def test_first_request_reports_loading_until_the_peers_are_in():
    release = threading.Event()

    def slow(ticker):
        release.wait(10)
        return _report(ticker, PE[ticker])

    medians = _medians(report=slow)
    first = medians.lookup("abc")
    assert first.state == LOADING and "Widgets" in first.message
    release.set()
    assert medians.wait("abc", timeout=10).state == READY


def test_no_industry_is_unavailable():
    assert _medians().lookup("nope") == IndustryComparison(UNAVAILABLE, message="Yahoo Finance lists no industry for NOPE.")


def test_a_failing_peer_does_not_stop_the_others():
    def report(ticker):
        if ticker == "def":
            raise RuntimeError("bug")
        return _report(ticker, PE[ticker])

    assert _medians(report=report).wait("zzz", timeout=10).medians["P/E"] == (30.0, 3)


def test_stale_industry_reloads_in_the_background_keeping_old_medians():
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    calls = []

    def report(ticker):
        calls.append(ticker)
        return _report(ticker, PE[ticker])

    medians = peers.IndustryMedians(lambda t: ("Widgets", ("abc", "def", "ghi", "jkl")), report, now=lambda: clock[0])
    medians.wait("abc", timeout=10)
    clock[0] += timedelta(hours=13)
    assert medians.lookup("abc").state == READY                        # old medians while reloading
    assert len(calls) >= 4


def test_with_industry_puts_the_median_beside_each_ratio():
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"P/E": (30.0, 3)})
    report = ratios.with_industry(_report("abc", 10.0), comparison)
    pe, peg, *_ = report.groups[0].ratios
    assert (pe.industry_median, pe.industry_count) == (30.0, 3)
    assert peg.industry_median is None and report.industry is comparison
