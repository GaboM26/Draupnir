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


def text(embed) -> str:
    return " ".join([embed.author.name or "", embed.title or "", embed.description or ""] + [f"{f.name} {f.value}" for f in embed.fields])


def test_not_a_command_is_ignored():
    assert respond(sources(), "hello") is None
    assert respond(sources(), "!nope abc") is None


def test_dcf_matches_the_web_page():
    reply = text(respond(sources(), "!DCF abc 2010Q2 years=2 growth=0.1 decline=0.5 discount=0.1 terminal_growth=0"))
    assert "$94.00" in reply and "Undervalued by 88.00%" in reply and "Undervalued by 56.67%" in reply
    latest = text(respond(sources(), "!dcf ABC years=2 growth=0.1 decline=0.5 discount=0.1 terminal_growth=0"))
    assert "2010Q2" in latest and "$94.00" in latest


def test_bad_input_is_a_message():
    assert "Usage" in respond(sources(), "!dcf").description
    assert "growth must be a number" in respond(sources(), "!dcf abc growth=lots").description
    assert "Unknown parameter 'speed'" in respond(sources(), "!pe abc speed=2").description
    assert "ZZZ is not in SEC" in respond(sources(), "!graham zzz").description


def test_summary_shows_each_model_or_why_not():
    reply = text(respond(sources(), "!summary abc"))
    assert "Discounted Cash Flow" in reply and "Graham rating" in reply and "$60.00" in reply


def test_help_lists_commands():
    reply = text(respond(sources(), "!help"))
    assert all(name in reply for name in ("!dcf", "!pe", "!graham", "!summary"))
