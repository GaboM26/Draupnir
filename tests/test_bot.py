from datetime import date

from draupnir.bot import Sources, respond
from draupnir.models.errors import AnalysisError
from draupnir.models.graham import ListingHistory
from draupnir.services import storage

from tests.api.conftest import COMPANY, FINANCIALS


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
    assert "Buffettology" not in reply                     # not on the summary yet (owner)


def test_buffett_card_shows_each_exit_pe_and_the_return_today():
    from tests.services.test_valuation_buffett import _company, _price

    def fetch(ticker):
        return COMPANY, _company()

    buffett = Sources(storage.CompanyStore(fetch), price=lambda ticker, day: _price(day),
                      quote=lambda ticker: (31.0, date(2026, 12, 21)), listing=lambda ticker: ListingHistory(None, {}))
    reply = text(respond(buffett, "!buffett abc 2025Q4 years=2 discount=0.1"))
    assert "Buffettology · 2025Q4" in reply
    assert "Median past P/E (14.5): value **$31.00**" in reply
    assert "return at today's price 10.00% a year" in reply  # $31 today is the 10% value
    assert "What today's price assumes" in reply and "EPS has to grow 10.00% a year for 1 year from $2.20 in year 1, against $2.00 in FY2025" in reply
    assert "Past EPS growth was 0.00% a year" in reply
    assert "Usage: `!buffett TICKER" in respond(buffett, "!buffett")[0].description

    def no_quote(ticker):
        raise AnalysisError("no price today")

    from dataclasses import replace
    reply = text(respond(replace(buffett, quote=no_quote), "!buffett abc 2025Q4 years=2 discount=0.1"))
    assert "return at the period-end price -0.80% a year" in reply
    assert "What the period-end price assumes" in reply and "For $38.00 to be fair" in reply


def test_help_lists_commands():
    reply = text(respond(sources(), "!help"))
    assert all(name in reply for name in ("!buffett", "!dcf", "!pe", "!graham", "!summary", "!ratios"))
    assert "`exit_pe=past P/E range` `max_pe=industry's` `growth=ROE x share kept` `growth_years=5` `final_growth=0.04` `payout=last fiscal year's`" in reply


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
    assert "ROE" in text(respond(sources(), "!explain abc earned on book value"))      # alias
    assert "P/E (TTM)" in text(respond(sources(), "!explain abc p/e"))                 # alias
    reply = text(respond(sources(), "!explain abc pe3"))                                # Graham-only line
    assert "No ratio" in reply and "add `graham`" in reply
    assert "Usage" in text(respond(sources(), "!explain abc"))


def test_summary_has_key_ratios():
    reply = text(respond(sources(), "!summary abc"))
    assert "Key ratios" in reply and "EV/EBITDA" in reply and "PEG" in reply
    assert "P/S **" in reply


def test_ratios_show_industry_medians():
    from dataclasses import replace

    from draupnir.models.ratios import IndustryComparison, READY
    from tests.api.conftest import FakeIndustry
    comparison = IndustryComparison(READY, "Widgets", ("DEF", "GHI", "JKL"), {"FCF yield": (0.05, 3)})
    with_industry = replace(sources(), industry=FakeIndustry(comparison))
    reply = text(respond(with_industry, "!ratios abc"))
    assert "Widgets" in reply and "industry" in reply and "5.0%" in reply
    assert "Widgets median: **5.0%** across 3 peers" in text(respond(with_industry, "!explain abc fcf yield"))


def compare_sources() -> Sources:
    import pandas as pd
    from dataclasses import replace

    from draupnir.models.financial import FINANCIAL_COLUMNS

    annual = pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY",
                            "qtrs": "0" if s == "BS" else "4", "data_date": "20101231"}
                           for s, n, v in (("IS", "EPS (Diluted)", 2.0), ("BS", "Shares Outstanding", 10e6))])
    rows = pd.concat([FINANCIALS, annual]).reindex(columns=list(FINANCIAL_COLUMNS))
    names = {"ko": "COCA COLA CO", "pep": "PEPSICO INC", "kdp": "KEURIG DR PEPPER INC"}
    def fetch(ticker):
        if ticker not in names:
            raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
        return {**COMPANY, "ticker": ticker, "name": names[ticker]}, rows

    return replace(sources(), companies=storage.CompanyStore(fetch),
                   industry_companies=lambda t: ("Beverages", (("ko", 0.5), ("pep", 0.25), ("kdp", 0.1))))


def test_compare_sets_a_ticker_beside_its_related_company():
    reply = text(respond(compare_sources(), "!compare KO"))
    assert "COCA COLA CO" in reply and "PEPSICO INC" in reply and "closest in size to KO in Beverages" in reply
    assert "Total capitalization" in reply and "Ratios:" in reply and "30.0x" in reply    # P/E = 60 / 2
    assert "P/E (fiscal year)" in reply
    assert "10.0m" in reply                                                                # shares in millions


def test_compare_two_chosen_tickers():
    reply = text(respond(compare_sources(), "!compare ko kdp"))
    assert "KEURIG DR PEPPER INC" in reply and "chosen for comparison" in reply and "PEPSICO INC" not in reply
    assert "Usage" in respond(compare_sources(), "!compare")[0].description
    assert "ZZZ" in respond(compare_sources(), "!compare zzz")[0].description


def test_email_sends_every_report_card():
    from dataclasses import replace

    sent = []
    reply = text(respond(replace(compare_sources(), send_email=lambda *message: sent.append(message)), "!email ko"))
    assert "sent by email" in reply
    (subject, plain, html, to), = sent
    assert to is None
    assert subject == "Draupnir report: COCA COLA CO (KO)"
    for part in (plain, html):
        assert all(title in part for title in ("Discounted Cash Flow", "Graham rating", "Key ratios", "PEPSICO INC",
                                               "No annual (10-K) figures"))    # Buffettology's card: no 10-Ks here
    assert "**" not in plain and "```" not in plain
    assert "<pre" in html and "<b>" in html and "**" not in html and "```" not in html


def test_email_failures_are_messages():
    from dataclasses import replace

    assert "not set up" in respond(sources(), "!email abc")[0].description
    def refuse(*message):
        raise AnalysisError("Email is not set up: add DRAUPNIR_EMAIL_TO to .env (see .env.example).")
    assert "DRAUPNIR_EMAIL_TO" in respond(replace(sources(), send_email=refuse), "!email abc")[0].description
    sent = []
    assert "ZZZ" in respond(replace(sources(), send_email=lambda *m: sent.append(m)), "!email zzz")[0].description
    assert not sent
    assert "one address" in respond(replace(sources(), send_email=lambda *m: sent.append(m)),
                                    "!email ko someone@x.com\nBcc: other@y.com")[0].description
    assert "not an email address" in respond(replace(sources(), send_email=lambda *m: sent.append(m)),
                                             "!email ko nobody")[0].description
    assert "one address" in respond(replace(sources(), send_email=lambda *m: sent.append(m)),
                                    "!email ko a@x.com b@y.com")[0].description
    assert not sent


def test_email_to_given_address():
    from dataclasses import replace

    sent = []
    reply = text(respond(replace(compare_sources(), send_email=lambda *message: sent.append(message)),
                         "!email ko friend@example.com"))
    assert "sent by email to friend@example.com" in reply
    assert sent[0][3] == "friend@example.com"


def test_summary_and_ratios_show_analysts_consensus():
    from dataclasses import replace

    from draupnir.models.valuation import EpsConsensus
    with_estimates = replace(sources(), consensus=lambda t: EpsConsensus(2.00, 2.42, 12, this_year_eps=2.20))
    for command in ("!summary abc", "!ratios abc", "!ratios abc graham"):
        reply = text(respond(with_estimates, command))
        assert "Analysts' consensus · 12 analysts" in reply and "**$2.20** this FY · **$2.42** next FY" in reply
        assert "**10.0%** (a year, last FY to next FY)" in reply and "forward P/E **" in reply
    assert "no analyst estimates on this bot" in text(respond(sources(), "!summary abc"))


def test_ratios_show_beta_and_dcf_uses_capm():
    from dataclasses import replace

    from draupnir.models.valuation import Beta, CapmInputs
    capm = lambda ticker, day: CapmInputs(Beta(1.3, 1.2, 60, date(2005, 7, 31), day, "SPY"), 0.04, day)
    with_capm = replace(sources(), capm=capm)
    assert "Adjusted beta" in text(respond(with_capm, "!ratios abc"))
    assert "Beta (adjusted)" in text(respond(with_capm, "!dcf abc"))
    assert "`discount=CAPM`" in text(respond(sources(), "!help"))


def test_valuation_cards_show_warnings():
    assert "Read this value with care" in text(respond(sources(), "!dcf abc"))
    assert "Cost of equity assumed at 9%" in text(respond(sources(), "!dcf abc"))
    assert "warnings: `!dcf abc`" in text(respond(sources(), "!summary abc"))


def test_summary_and_graham_show_the_growth_formula():
    from dataclasses import replace

    from tests.services.test_graham import AAA, _company

    annual = replace(sources(), companies=storage.CompanyStore(lambda ticker: (COMPANY, _company())), aaa_yield=AAA,
                     quote=lambda ticker: (30.0, date(2026, 12, 2)))
    assert "Growth formula (1974): **$77.48**" in text(respond(annual, "!summary abc"))
    card = text(respond(annual, "!graham abc"))
    assert "= 4.60 (3-year avg EPS) x (8.5 + 2 x 5.32" in card and "growth 5.32% a year" in card
    assert "Growth formula (1974): not computable" in text(respond(replace(annual, aaa_yield=None), "!summary abc"))


def test_summary_of_a_fund_is_its_fund_card():
    from draupnir.models.errors import FundTickerError
    from draupnir.models.fund import FundProfile

    from tests.api.conftest import FUND

    def fetch(ticker):
        raise FundTickerError(ticker)

    fund_sources = Sources(storage.CompanyStore(fetch), price=lambda ticker, day: 50.0,
                           quote=lambda ticker: (99.0, date(2026, 12, 4)), listing=lambda ticker: None,
                           funds=storage.Store(lambda ticker: FUND),
                           fund_profile=lambda ticker: FundProfile("Example 500 ETF", expense_ratio=0.0009, nav=100.0, pe=22.2))
    reply = text(respond(fund_sources, "!summary etf"))
    assert "Fund summary · holdings as of 2026-09-30" in reply and "Example 500 ETF (ETF)" in reply
    assert "Expense ratio **0.09%**" in reply and "(1.00% below)" in reply and "2 positions" in reply
    assert "P/E **22.2x** · P/B n/a" in reply
    assert "60.00%` Apple Inc (AAPL)" in reply and "Cash fund · Short-term investment vehicle" in reply


def test_bond_and_unsupported_fund_cards():
    from draupnir.models.errors import FundTickerError

    from tests.api.conftest import BOND_FUND, CAPM, FUND_PROFILES

    def fetch(ticker):
        raise FundTickerError(ticker)

    fund_sources = Sources(storage.CompanyStore(fetch), price=lambda ticker, day: 50.0,
                           quote=lambda ticker: (99.0, date(2026, 12, 4)), listing=lambda ticker: None,
                           funds=storage.Store(lambda ticker: BOND_FUND if ticker == "bond" else None),
                           fund_profile=lambda ticker: FUND_PROFILES[ticker], capm=lambda ticker, day: CAPM)
    bond = text(respond(fund_sources, "!summary bond"))
    for line in ("Yield to maturity **", "Expected return (Bogle) **", "Duration **5.0 years (fund)**", "3-5 years",
                 "Credit quality", "BBB 40.0%", "**0.12** (adjusted 0.41)", "4.00% 2031"):
        assert line in bond, line
    assert "P/E" not in bond
    gold = text(respond(fund_sources, "!summary gld"))
    assert "Not supported" in gold and "holds a commodity or crypto asset directly" in gold
    assert "**$99.00**" in gold and "**0.12** (adjusted 0.41)" in gold and "Largest holdings" not in gold
