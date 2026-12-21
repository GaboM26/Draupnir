"""A bank's ratios wherever they are shown: the web page, the JSON API, the bot and as an industry peer."""
from datetime import date

import pytest

from draupnir import cli
from draupnir.api import create_app
from draupnir.bot import Sources, _ratio_text, respond
from draupnir.clients import yahoo
from draupnir.models.ratios import USD_MILLIONS, Ratio
from draupnir.services import storage

from tests.api.conftest import COMPANY
from tests.services.test_ratios import BALANCE, PER_QUARTER, financials
from tests.test_bot import text

BANK = COMPANY | {"sector": "Financials"}
# TTM: net income 40 on assets 1,000 = 4.00%; provision 4 x -$334.5m = -$1,338m over loans of $100bn = -1.34%.
ROWS = financials([*PER_QUARTER, ("IS", "Provision For Credit Losses", -334.5e6)],
                  balance=[*BALANCE, ("Loans, Net Of Allowance", 100e9)])
QUOTE = (60.0, date(2026, 11, 30))


@pytest.fixture
def web():
    return create_app(storage.CompanyStore(lambda t: (BANK, ROWS)), price=lambda t, d: 50.0, quote=lambda t: QUOTE,
                      listing=lambda t: None, tickers=lambda: []).test_client()


def test_api(web):
    groups = web.get("/api/ratios?ticker=abc").get_json()["report"]["groups"]
    group = next(g for g in groups if g["name"] == "Financials")
    assert [(r["name"], r["kind"]) for r in group["ratios"]] == [
        ("Leverage", "x"), ("ROA", "%2"), ("ROE", "%"), ("Loan loss provision", "$m"), ("Provision / loans", "%2")]
    values = {r["name"]: r["value"] for r in group["ratios"]}
    assert values["Loan loss provision"] == pytest.approx(-1_338e6, rel=1e-3)
    assert values["ROA"] == pytest.approx(0.04) and values["Provision / loans"] == pytest.approx(-0.0134, rel=1e-2)


def test_bot():
    sources = Sources(storage.CompanyStore(lambda t: (BANK, ROWS)), price=lambda t, d: 50.0, quote=lambda t: QUOTE,
                      listing=lambda t: None)
    for command in ("!ratios abc", "!summary abc"):
        reply = text(respond(sources, command))
        assert "Leverage" in reply and "-$1,338 m" in reply and "4.00%" in reply
    reply = text(respond(sources, "!explain abc leverage"))
    assert "2.5x" in reply and "DuPont" in reply


def test_peer(monkeypatch):
    monkeypatch.setattr(cli, "load_company", lambda ticker, sec: (BANK, ROWS))
    monkeypatch.setattr(yahoo, "latest_price", lambda ticker: QUOTE)
    assert "Financials" in [g.name for g in cli.peer_ratios("abc", sec=None).groups]


def test_amounts_that_round_to_zero_have_no_sign():
    assert _ratio_text(Ratio("Loan loss provision", -0.2e6, USD_MILLIONS, "")) == "$0 m"
