import threading
from datetime import UTC, date, datetime

import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services import graham, graham_finder
from draupnir.services.graham_finder import CURRENT_ASSETS, CURRENT_LIABILITIES, NET_INCOME, GrahamFinder
from tests.services.test_graham import _company

TODAY = date(2027, 1, 4)
NOW = datetime(2027, 1, 4, 12, tzinfo=UTC)


def _frames(data):
    return lambda tag, period: data.get((tag, period), {})


def test_candidates_are_those_no_reported_figure_rules_out():
    listed = {1: "good", 2: "loss", 3: "oldloss", 4: "tight", 5: "once", 6: "bank", 7: "noincome"}
    frames = {
        (NET_INCOME, "CY2022"): {3: -1.0},                  # out of every five years that end in 2025 or later
        (NET_INCOME, "CY2023"): {1: 5.0, 2: -5.0},
        (NET_INCOME, "CY2025"): {1: 5.0, 2: 5.0},
        (CURRENT_ASSETS, "CY2025Q4I"): {1: 150.0, 2: 300.0, 3: 200.0, 4: 149.0, 5: 100.0, 7: 200.0},
        (CURRENT_LIABILITIES, "CY2025Q4I"): {1: 100.0, 2: 100.0, 3: 100.0, 4: 100.0, 5: 100.0, 7: 100.0},
        (CURRENT_ASSETS, "CY2026Q3I"): {4: 140.0, 5: 160.0},
        (CURRENT_LIABILITIES, "CY2026Q3I"): {4: 100.0, 5: 100.0, 6: 100.0},
        (CURRENT_ASSETS, "CY2025Q3I"): {4: 900.0},          # older than any latest 10-K
        (CURRENT_LIABILITIES, "CY2025Q3I"): {4: 100.0},
    }
    assert graham_finder.candidates(listed, _frames(frames), TODAY) == ["good", "oldloss", "once", "noincome"]


def _rating(ticker, price=30.0, **company):
    return graham.rate(ticker, f"{ticker.upper()} CORP", 3571, _company(**company), lambda t: (price, date(2026, 12, 31)))


def test_a_match_carries_the_price_result_of_its_own_grade():
    cheap = graham_finder.match(_rating("abc", 10.0), "Information Technology")
    assert (cheap.grade, cheap.value_name, cheap.price_passes) == ("Defensive", "Graham Number", True)
    assert cheap.discount == pytest.approx(1 - 10.0 / cheap.value) and cheap.discount > 0
    dear = graham_finder.match(_rating("abc", 500.0), None)
    assert dear.price_passes is False and dear.discount < 0
    enterprising = graham_finder.match(_rating("abc", loss_year=2002), None)        # a loss nine years back
    assert (enterprising.grade, enterprising.value_name) == ("Enterprising", "Serenity Number")
    assert graham_finder.match(_rating("abc", loss_year=2010), None) is None


def _finder(tmp_path, rate, tickers=("abc", "dear", "cheap", "bad")):
    listed = {cik: ticker for cik, ticker in enumerate(tickers)}
    frames = {(CURRENT_ASSETS, "CY2026Q4I"): dict.fromkeys(listed, 2.0), (CURRENT_LIABILITIES, "CY2026Q4I"): dict.fromkeys(listed, 1.0)}
    return GrahamFinder(lambda: listed, _frames(frames), rate, tmp_path / "new" / "finder.json", now=lambda: NOW)


def _search(finder):
    finder.start()
    for thread in threading.enumerate():
        if thread.name == "graham-finder":
            thread.join(timeout=60)
    status = finder.status()
    assert not status.running
    return status


def _by_name(ticker):
    if ticker == "bad":
        raise AnalysisError("No annual (10-K) figures loaded for this company.")
    return _rating(ticker, {"abc": 20.0, "dear": 500.0, "cheap": 10.0}[ticker]), "Industrials"


def test_a_search_lists_the_cheapest_first_and_is_kept_on_disk(tmp_path):
    status = _search(_finder(tmp_path, _by_name))
    assert (status.checked, status.total, status.found, status.error) == (4, 4, 3, "")
    report = status.report
    assert [m.ticker for m in report.matches] == ["cheap", "abc", "dear"]
    assert (report.listed, report.rated, report.unrated, report.finished) == (4, 3, 1, NOW)
    assert _finder(tmp_path, _by_name).status().report == report                    # after a restart


def test_a_company_that_crashes_does_not_stop_the_search(tmp_path):
    def rate(ticker):
        if ticker == "bad":
            raise ZeroDivisionError
        return _by_name(ticker)
    assert _search(_finder(tmp_path, rate)).report.unrated == 1


def test_a_company_that_fails_once_is_tried_again(tmp_path):
    asked = []

    def rate(ticker):
        asked.append(ticker)
        if asked.count("cheap") == 1 and ticker == "cheap":
            raise ConnectionError("no route")
        return _by_name(ticker)
    status = _search(_finder(tmp_path, rate))
    assert status.report.matches[0].ticker == "cheap" and status.report.unrated == 1
    assert (status.checked, status.total) == (4, 4)
    assert asked.count("abc") == 1 and asked.count("bad") == 2


def test_a_search_with_most_companies_unrated_keeps_the_last_report(tmp_path):
    before = _search(_finder(tmp_path, _by_name)).report

    def down(ticker):
        raise AnalysisError("Yahoo Finance is unavailable.")
    status = _search(_finder(tmp_path, down))
    assert "4 of 4 companies could not be rated" in status.error
    assert status.report == before and _finder(tmp_path, _by_name).status().report == before


def test_starting_twice_runs_one_search(tmp_path):
    go, asked = threading.Event(), []

    def rate(ticker):
        asked.append(ticker)
        go.wait(60)
        return _by_name(ticker)
    finder = _finder(tmp_path, rate, ("abc", "dear"))
    finder.start()
    finder.start()
    assert finder.status().running
    go.set()
    for thread in threading.enumerate():
        if thread.name == "graham-finder":
            thread.join(timeout=60)
    assert sorted(asked) == ["abc", "dear"]


def test_results_that_cannot_be_saved_are_shown_with_a_warning(tmp_path):
    (tmp_path / "new").write_text("a file where the folder should be")
    status = _search(_finder(tmp_path, _by_name))
    assert len(status.report.matches) == 3 and "could not be saved" in status.error


@pytest.mark.parametrize("text", ["{", "[]", '{"matches": [{"ticker": "abc"}]}'])
def test_an_unreadable_saved_report_counts_as_none(tmp_path, text):
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "finder.json").write_text(text)
    assert _finder(tmp_path, _by_name).status().report is None
