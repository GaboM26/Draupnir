from datetime import date

from draupnir.bot import Sources, respond
from draupnir.models.errors import AnalysisError
from draupnir.models.graham import ListingHistory
from draupnir.services import storage

from tests.api.test_app import COMPANY, FINANCIALS


def sources() -> Sources:
    def fetch(ticker):
        if ticker != "abc":
            raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
        return COMPANY, FINANCIALS

    return Sources(storage.CompanyStore(fetch), price=lambda ticker, day: 50.0,
                   quote=lambda ticker: (60.0, date(2026, 11, 30)),
                   listing=lambda ticker: ListingHistory(date(1990, 3, 1), {}))


def text(embeds) -> str:
    return " ".join(part for e in embeds for part in
                    [e.author.name or "", e.title or "", e.description or ""] + [f"{f.name} {f.value}" for f in e.fields])


def test_not_a_command_is_ignored():
    assert respond(sources(), "hello") is None
    assert respond(sources(), "!nope abc") is None


def test_dcf_matches_the_web_page():
    reply = text(respond(sources(), "!DCF abc 2010Q2 years=2 growth=0.1 decline=0.5 discount=0.1 terminal_growth=0"))
    assert "$94.00" in reply and "Undervalued by 88.00%" in reply and "Undervalued by 56.67%" in reply
    latest = text(respond(sources(), "!dcf ABC years=2 growth=0.1 decline=0.5 discount=0.1 terminal_growth=0"))
    assert "2010Q2" in latest and "$94.00" in latest


def test_bad_input_is_a_message():
    assert "Usage" in respond(sources(), "!dcf")[0].description
    assert "growth must be a number" in respond(sources(), "!dcf abc growth=lots")[0].description
    assert "Unknown parameter 'speed'" in respond(sources(), "!pe abc speed=2")[0].description
    assert "ZZZ is not in SEC" in respond(sources(), "!graham zzz")[0].description


def test_summary_shows_each_model_or_why_not():
    reply = text(respond(sources(), "!summary abc"))
    assert "Discounted Cash Flow" in reply and "Graham rating" in reply and "$60.00" in reply


def test_help_lists_commands():
    reply = text(respond(sources(), "!help"))
    assert all(name in reply for name in ("!dcf", "!pe", "!graham", "!summary", "!ratios"))


def test_ratios_show_values_and_why_others_are_missing():
    reply = text(respond(sources(), "!ratios abc"))
    assert "Key ratios · 2010Q2" in reply and "$60.00" in reply
    assert "P/B" in reply and "EPS not reported" in reply   # fixture has no income statement


def test_ratios_graham_standard():
    reply = text(respond(sources(), "!ratios abc graham"))
    assert "Graham evaluation · 2010Q2" in reply


def test_ratios_show_benchmarks():
    reply = text(respond(sources(), "!ratios abc"))
    assert "at least 5% ✓" not in reply                 # mark sits before the benchmark
    assert "✓ at least 5%" in reply                      # FCF yield 80 / 600 = 13.3%
    assert "Information Technology" in reply             # sector line on every card


def test_explain_one_ratio():
    reply = text(respond(sources(), "!explain abc fcf yield"))
    assert "FCF yield · Modern benchmarks" in reply and "at least 5%" in reply and "✓ meets" in reply
    assert "What the literature says" in reply and "How it is computed" in reply
    reply = text(respond(sources(), "!explain abc EV/EBITDA graham"))
    assert "Graham evaluation" in reply and "Not a Graham measure" in reply
    assert "Earned on book value" in text(respond(sources(), "!explain abc roe"))      # alias
    reply = text(respond(sources(), "!explain abc pe3"))                                # Graham-only line
    assert "No ratio" in reply and "add `graham`" in reply
    assert "Usage" in text(respond(sources(), "!explain abc"))


def test_summary_has_key_ratios():
    reply = text(respond(sources(), "!summary abc"))
    assert "Key ratios" in reply and "EV/EBITDA" in reply and "PEG" in reply


def test_ratios_show_industry_medians():
    from dataclasses import replace

    from draupnir.models.ratios import IndustryComparison, READY
    from tests.api.test_app import FakeIndustry
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"FCF yield": (0.05, 3)})
    with_industry = replace(sources(), industry=FakeIndustry(comparison))
    reply = text(respond(with_industry, "!ratios abc"))
    assert "Widgets" in reply and "industry" in reply and "5.0%" in reply
    assert "Widgets median: **5.0%** across 3 peers" in text(respond(with_industry, "!explain abc fcf yield"))
